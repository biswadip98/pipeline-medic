"""The Ops numbers (D54): the JSON for the dashboard and the Prometheus text, both
read from one database, checked against rows with known times."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
import pytest
from agent.budget import MAX_CALLS_PER_DAY
from backend.db import connect
from fastapi.testclient import TestClient
from helpers.backend_support import Agent, add_user, create, record, rows
from prometheus_client.parser import text_string_to_metric_families

from backend import metrics

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def seed_incident(
    url: str,
    status: str,
    *,
    created: datetime = T0,
    proposal_after: float | None = None,
    decision_after: float | None = None,
    resolved_after: float | None = None,
    decision: str = "approved",
) -> UUID:
    """One incident with times we chose, in whatever state we need."""
    with connect(url) as c:
        incident = c.execute(
            "INSERT INTO incidents (pr_number, status, created_at, updated_at)"
            " VALUES (8, %s, %s, %s) RETURNING id",
            (status, created, created),
        ).fetchone()["id"]
        proposal = None
        if proposal_after is not None:
            proposal = c.execute(
                "INSERT INTO proposals (incident_id, outcome, status, reason, head_sha,"
                " guardrail_failures, matches, files_read, created_at)"
                " VALUES (%s, 'proposed', 'proposed', 'x', 'abc', '[]', '[]', '[]', %s)"
                " RETURNING id",
                (incident, created + timedelta(seconds=proposal_after)),
            ).fetchone()["id"]
        if decision_after is not None:
            approver = c.execute(
                "INSERT INTO users (name, role, token_hash) VALUES (%s, 'approver', %s)"
                " RETURNING id",
                (f"a-{incident}", f"h-{incident}"),
            ).fetchone()["id"]
            c.execute(
                "INSERT INTO approvals (proposal_id, incident_id, decision, approver_id,"
                " approver_role, proposal_hash, head_sha, created_at)"
                " VALUES (%s, %s, %s, %s, 'approver', 'h', 'abc', %s)",
                (
                    proposal,
                    incident,
                    decision,
                    approver,
                    created + timedelta(seconds=decision_after),
                ),
            )
        if resolved_after is not None:
            c.execute(
                "INSERT INTO audit_log (time, actor, action, incident_id)"
                " VALUES (%s, 'executor', 'execution.resolved', %s)",
                (created + timedelta(seconds=resolved_after), incident),
            )
    return incident


def add_calls(
    url: str,
    incident: UUID,
    proposal: UUID,
    days_ago: int = 0,
    **fields: Any,
) -> None:
    call = {
        "provider": "Groq",
        "model": "m1",
        "attempt": 1,
        "ok": True,
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "latency_ms": 1500,
        "cost_usd": 0.0,
    } | fields
    with connect(url) as c:
        c.execute(
            "INSERT INTO model_calls (incident_id, proposal_id, provider, model,"
            " attempt, ok, prompt_tokens, completion_tokens, latency_ms, cost_usd,"
            " created_at) VALUES (%(incident)s, %(proposal)s, %(provider)s,"
            " %(model)s, %(attempt)s, %(ok)s, %(prompt_tokens)s,"
            " %(completion_tokens)s, %(latency_ms)s, %(cost_usd)s,"
            " now() - make_interval(days => %(days)s))",
            {**call, "incident": incident, "proposal": proposal, "days": days_ago},
        )


def a_proposal(url: str, incident: UUID) -> UUID:
    return rows(url, f"SELECT id FROM proposals WHERE incident_id = '{incident}'")[0][
        "id"
    ]


def families(text: str) -> dict[str, Any]:
    return {f.name: f for f in text_string_to_metric_families(text)}


def sample(text: str, name: str, **labels: str) -> float:
    for family in text_string_to_metric_families(text):
        for s in family.samples:
            if s.name == name and all(s.labels.get(k) == v for k, v in labels.items()):
                return s.value
    raise AssertionError(f"no sample {name} {labels}")


def scrape(url: str) -> str:
    from prometheus_client import CollectorRegistry, generate_latest

    registry = CollectorRegistry()
    registry.register(metrics.Collector(url))
    return generate_latest(registry).decode()


# ---- an empty system


def test_with_no_incidents_everything_is_zero_and_no_rate_is_made_up(
    database_url: str,
) -> None:
    out = metrics.summary(database_url)
    assert out["incidents"]["total"] == 0
    assert set(out["incidents"]["by_status"].values()) == {0}
    assert out["rates"]["fix_rate"] is None and out["rates"]["escalation_rate"] is None
    assert out["durations_seconds"]["mttr"]["count"] == 0
    assert out["durations_seconds"]["mttr"]["median"] is None
    assert out["model"]["calls_today"] == 0
    assert out["model"]["daily_cap"] == MAX_CALLS_PER_DAY == 50
    assert len(out["model"]["tokens_per_day"]) == 14
    text = scrape(database_url)
    assert "pipelinemedic_fix_rate" not in text
    assert sample(text, "pipelinemedic_model_calls_today") == 0


# ---- times


def test_durations_are_measured_between_the_right_events(database_url: str) -> None:
    # reported 09:00, proposal 09:01, approved 09:06 (waited 5 min), resolved 09:16
    seed_incident(
        database_url,
        "resolved",
        proposal_after=60,
        decision_after=360,
        resolved_after=960,
    )
    seed_incident(
        database_url,
        "resolved",
        proposal_after=30,
        decision_after=130,
        resolved_after=430,
    )
    d = metrics.summary(database_url)["durations_seconds"]
    assert d["mttr"]["count"] == 2 and d["mttr"]["mean"] == 695.0
    assert d["mttr"]["median"] == 695.0
    # waited: 300 s and 100 s
    assert d["approval_wait"]["mean"] == 200.0
    # approval to resolved: 600 s and 300 s
    assert d["approval_to_resolved"]["mean"] == 450.0


def test_a_rejected_decision_counts_as_waiting_but_not_as_resolved_time(
    database_url: str,
) -> None:
    seed_incident(
        database_url,
        "declined",
        proposal_after=0,
        decision_after=90,
        decision="rejected",
    )
    d = metrics.summary(database_url)["durations_seconds"]
    assert d["approval_wait"]["count"] == 1 and d["approval_wait"]["mean"] == 90.0
    assert d["mttr"]["count"] == 0 and d["approval_to_resolved"]["count"] == 0


def test_an_incident_that_is_not_resolved_has_no_mttr(database_url: str) -> None:
    seed_incident(database_url, "merging", proposal_after=1, decision_after=2)
    assert metrics.summary(database_url)["durations_seconds"]["mttr"]["count"] == 0


# ---- rates


def test_fix_rate_and_escalation_rate_use_the_documented_denominators(
    database_url: str,
) -> None:
    for status in ["resolved", "resolved", "failed_after_merge", "declined"]:
        seed_incident(database_url, status)
    for status in ["escalated", "escalated", "rejected", "failed"]:
        seed_incident(database_url, status)
    for status in ["running", "proposed", "executing"]:  # not over yet
        seed_incident(database_url, status)
    out = metrics.summary(database_url)
    assert out["incidents"]["total"] == 11
    rates = out["rates"]
    # over: 4 + 4 = 8 of which 2 resolved
    assert rates["over"] == 8 and rates["fix_rate"] == 0.25
    # diagnosed: everything except running and failed = 9; escalated 2
    assert rates["diagnosed"] == 9 and rates["escalation_rate"] == round(2 / 9, 4)
    assert out["incidents"]["by_status"]["resolved"] == 2


# ---- model calls


def test_model_calls_today_ignore_yesterday_and_tokens_are_per_day(
    database_url: str,
) -> None:
    incident = seed_incident(database_url, "proposed", proposal_after=1)
    proposal = a_proposal(database_url, incident)
    for _ in range(3):
        add_calls(database_url, incident, proposal)
    add_calls(database_url, incident, proposal, days_ago=1, prompt_tokens=500)
    model = metrics.summary(database_url)["model"]
    assert model["calls_today"] == 3
    today, yesterday = model["tokens_per_day"][-1], model["tokens_per_day"][-2]
    assert (today["calls"], today["prompt_tokens"], today["completion_tokens"]) == (
        3,
        300,
        60,
    )
    assert yesterday["prompt_tokens"] == 500
    assert model["tokens_per_day"][0]["calls"] == 0  # a quiet day is a zero, not a gap
    assert model["totals"]["calls"] == 4 and model["totals"]["unpriced_calls"] == 0


def test_cost_is_summed_and_unpriced_calls_are_told_apart_from_free(
    database_url: str,
) -> None:
    incident = seed_incident(database_url, "proposed", proposal_after=1)
    proposal = a_proposal(database_url, incident)
    add_calls(database_url, incident, proposal, cost_usd=0.0135, model="paid")
    add_calls(database_url, incident, proposal, cost_usd=0.0, model="free")
    add_calls(database_url, incident, proposal, cost_usd=None, model="mystery")
    totals = metrics.summary(database_url)["model"]["totals"]
    assert totals["cost_usd"] == pytest.approx(0.0135) and totals["unpriced_calls"] == 1


# ---- Prometheus text


def test_prometheus_text_has_the_same_numbers(database_url: str) -> None:
    seed_incident(
        database_url,
        "resolved",
        proposal_after=60,
        decision_after=360,
        resolved_after=960,
    )
    seed_incident(database_url, "escalated")
    incident = seed_incident(database_url, "proposed", proposal_after=1)
    proposal = a_proposal(database_url, incident)
    add_calls(database_url, incident, proposal, model="m1", latency_ms=1500)
    add_calls(
        database_url,
        incident,
        proposal,
        model="m1",
        ok=False,
        latency_ms=300,
        prompt_tokens=None,
        completion_tokens=None,
        cost_usd=None,
    )
    text = scrape(database_url)
    assert sample(text, "pipelinemedic_incidents", status="resolved") == 1
    assert sample(text, "pipelinemedic_incidents", status="escalated") == 1
    # over: resolved + escalated = 2, one resolved
    assert sample(text, "pipelinemedic_fix_rate") == 0.5
    assert sample(text, "pipelinemedic_escalation_rate") == round(1 / 3, 4)
    assert sample(text, "pipelinemedic_mttr_seconds_count") == 1
    assert sample(text, "pipelinemedic_mttr_seconds_sum") == 960
    # 960 s: in the 1800 bucket, not in the 600 one
    assert sample(text, "pipelinemedic_mttr_seconds_bucket", le="600.0") == 0
    assert sample(text, "pipelinemedic_mttr_seconds_bucket", le="1800.0") == 1
    assert sample(text, "pipelinemedic_mttr_seconds_bucket", le="+Inf") == 1
    assert sample(text, "pipelinemedic_approval_wait_seconds_sum") == 300
    assert sample(text, "pipelinemedic_approval_to_resolved_seconds_sum") == 600
    assert sample(text, "pipelinemedic_model_calls_total", model="m1", ok="true") == 1
    assert sample(text, "pipelinemedic_model_calls_total", model="m1", ok="false") == 1
    assert (
        sample(text, "pipelinemedic_model_tokens_total", model="m1", direction="prompt")
        == 100
    )
    assert (
        sample(text, "pipelinemedic_model_call_latency_seconds_count", model="m1") == 2
    )
    assert (
        sample(
            text,
            "pipelinemedic_model_call_latency_seconds_bucket",
            model="m1",
            le="0.5",
        )
        == 1
    )
    assert sample(text, "pipelinemedic_model_calls_today") == 2
    assert sample(text, "pipelinemedic_model_calls_daily_cap") == 50


def test_every_metric_name_is_ours_and_a_name_is_declared_once(
    database_url: str,
) -> None:
    incident = seed_incident(database_url, "proposed", proposal_after=1)
    proposal = a_proposal(database_url, incident)
    add_calls(database_url, incident, proposal, model="a")
    add_calls(database_url, incident, proposal, model="b")
    text = scrape(database_url)
    types = [line for line in text.splitlines() if line.startswith("# TYPE")]
    names = [line.split()[2] for line in types]
    assert len(names) == len(set(names))
    assert all(n.startswith("pipelinemedic_") for n in names)


# ---- the API


def local(client: TestClient, host: str = "127.0.0.1") -> TestClient:
    return TestClient(client.app, client=(host, 50000), raise_server_exceptions=False)


def test_ops_summary_is_for_every_signed_in_role(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = make(Agent())
    viewer = add_user(database_url, "vera", "viewer")
    assert client.get("/ops/summary", headers=viewer).status_code == 200
    body = client.get("/ops/summary", headers=viewer).json()
    assert {"incidents", "durations_seconds", "rates", "model"} <= set(body)
    assert TestClient(client.app).get("/ops/summary").status_code == 401
    assert "ops.viewed" in [
        r["action"] for r in rows(database_url, "SELECT action FROM audit_log")
    ]


def test_metrics_answers_this_machine_without_a_token(
    make: Callable[..., TestClient],
) -> None:
    client = make(Agent())
    for host in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        answer = local(client, host).get("/metrics")
        assert answer.status_code == 200, host
        assert answer.headers["content-type"].startswith("text/plain")
        assert "pipelinemedic_incidents" in answer.text


@pytest.mark.parametrize(
    "host", ["10.0.0.5", "192.168.1.20", "8.8.8.8", "2001:db8::1", "testclient"]
)
def test_metrics_refuses_every_other_machine_and_says_so_in_the_audit(
    make: Callable[..., TestClient], database_url: str, host: str
) -> None:
    client = make(Agent())
    assert local(client, host).get("/metrics").status_code == 403
    [entry] = rows(
        database_url,
        "SELECT details FROM audit_log WHERE action = 'metrics.refused'",
    )
    assert entry["details"]["client"] == host


@pytest.mark.parametrize(
    "header",
    [
        {"X-Forwarded-For": "203.0.113.9"},
        {"Forwarded": "for=203.0.113.9"},
        {"X-Real-IP": "203.0.113.9"},
    ],
)
def test_a_request_through_a_proxy_is_refused_even_from_localhost(
    make: Callable[..., TestClient], header: dict[str, str]
) -> None:
    answer = local(make(Agent())).get("/metrics", headers=header)
    assert answer.status_code == 403


def test_metrics_is_not_in_the_public_api_description(
    make: Callable[..., TestClient],
) -> None:
    assert "/metrics" not in make(Agent()).get("/openapi.json").json()["paths"]


def test_metrics_says_503_when_the_database_is_gone(
    make: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: Any) -> Any:
        raise psycopg.OperationalError("down")

    client = local(make(Agent()))
    monkeypatch.setattr(metrics.Collector, "collect", broken)
    assert client.get("/metrics").status_code == 503


# ---- per incident


CALLS = [
    {
        "provider": "OpenRouter",
        "model": "vendor/paid",
        "attempt": 1,
        "ok": False,
        "latency_ms": 900,
        "prompt_tokens": None,
        "completion_tokens": None,
        "cost_usd": None,
    },
    {
        "provider": "OpenRouter",
        "model": "vendor/paid",
        "attempt": 2,
        "ok": True,
        "latency_ms": 2100,
        "prompt_tokens": 2000,
        "completion_tokens": 500,
        "cost_usd": 0.0135,
    },
]


def test_an_incident_shows_its_calls_tokens_time_and_cost(
    make: Callable[..., TestClient],
) -> None:
    client = make(Agent(record(model_calls=CALLS)))
    detail = client.get(f"/incidents/{create(client)}").json()
    assert [c["attempt"] for c in detail["model_calls"]] == [1, 2]
    assert detail["usage"] == {
        "calls": 2,
        "prompt_tokens": 2000,
        "completion_tokens": 500,
        "latency_ms": 3000,
        "cost_usd": 0.0135,
        "unpriced_calls": 1,
    }


def test_an_incident_without_model_calls_has_empty_usage(
    make: Callable[..., TestClient],
) -> None:
    client = make(Agent(record()))
    detail = client.get(f"/incidents/{create(client)}").json()
    assert detail["model_calls"] == []
    assert detail["usage"]["calls"] == 0 and detail["usage"]["cost_usd"] is None


def test_a_free_call_costs_zero_not_nothing(make: Callable[..., TestClient]) -> None:
    free = [{**CALLS[1], "cost_usd": 0.0, "provider": "Groq"}]
    client = make(Agent(record(model_calls=free)))
    assert client.get(f"/incidents/{create(client)}").json()["usage"]["cost_usd"] == 0.0
