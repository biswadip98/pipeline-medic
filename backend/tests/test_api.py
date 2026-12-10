"""The API on a real test database, with a fake agent."""

from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from backend.db import connect, init_db
from fastapi.testclient import TestClient
from helpers.backend_support import (
    DIFF,
    SECRET,
    SHA,
    Agent,
    actions,
    create,
    record,
    rows,
)

from backend import store


def test_creating_an_incident_runs_the_agent_and_stores_the_proposal(
    make: Callable[..., TestClient], database_url: str
) -> None:
    agent = Agent()
    with make(agent) as client:
        response = client.post("/incidents", json={"pr_number": 8})
        assert response.status_code == 201
        body = response.json()
        assert body["pr_number"] == 8 and body["status"] == "proposed"
        assert body["head_sha"] == SHA
    assert agent.asked == [8]
    [proposal] = rows(database_url, "SELECT * FROM proposals")
    assert str(proposal["incident_id"]) == body["id"]
    assert proposal["proposal"]["fix_diff"] == DIFF
    assert proposal["runbook_id"] == "RB-003" and proposal["head_sha"] == SHA
    assert proposal["diff_sha256"] == store.diff_hash(proposal["proposal"])
    assert len(proposal["diff_sha256"]) == 64


def test_the_trace_id_of_the_agent_run_is_kept_on_the_proposal(
    make: Callable[..., TestClient],
) -> None:
    trace_id = "ab" * 16
    with make(Agent(record(trace_id=trace_id))) as client:
        incident = client.get(f"/incidents/{create(client)}").json()
    assert incident["proposals"][0]["trace_id"] == trace_id


def test_a_run_without_a_trace_id_is_still_stored(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent(record())) as client:
        incident = client.get(f"/incidents/{create(client)}").json()
    assert incident["proposals"][0]["trace_id"] is None


@pytest.mark.parametrize("outcome", ["proposed", "escalated", "rejected"])
def test_every_outcome_is_kept(make: Callable[..., TestClient], outcome: str) -> None:
    with make(Agent(record(outcome))) as client:
        incident = client.get(f"/incidents/{create(client)}").json()
    assert incident["status"] == outcome
    assert incident["reason"] == f"because {outcome}"
    [proposal] = incident["proposals"]
    assert proposal["outcome"] == outcome
    if outcome == "escalated":
        assert proposal["proposal"] is None and proposal["diff_sha256"] is None
    if outcome == "rejected":
        assert proposal["guardrail_failures"] == ["too long"]


def test_list_shows_newest_first_and_can_page(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent()) as client:
        ids = [create(client, pr) for pr in (1, 2, 3)]
        everything = client.get("/incidents").json()
        assert [UUID(i["id"]) for i in everything] == ids[::-1]
        first = client.get("/incidents", params={"limit": 1}).json()
        rest = client.get("/incidents", params={"limit": 5, "offset": 1}).json()
    assert [i["pr_number"] for i in first] == [3]
    assert [i["pr_number"] for i in rest] == [2, 1]


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}])
def test_bad_paging_is_refused(
    make: Callable[..., TestClient], params: dict[str, int]
) -> None:
    with make(Agent()) as client:
        assert client.get("/incidents", params=params).status_code == 422


def test_an_unknown_incident_is_404(make: Callable[..., TestClient]) -> None:
    with make(Agent()) as client:
        assert client.get(f"/incidents/{uuid4()}").status_code == 404
        assert client.get("/incidents/not-an-id").status_code == 422


@pytest.mark.parametrize(
    "body",
    [{}, {"pr_number": 0}, {"pr_number": -1}, {"pr_number": "8"}, {"pr_number": 1.5},
     {"pr_number": True}, {"pr_number": 8, "extra": 1}, {"pr_number": None}],
)  # fmt: skip
def test_bad_pr_numbers_never_reach_the_agent(
    make: Callable[..., TestClient], database_url: str, body: dict[str, Any]
) -> None:
    agent = Agent()
    with make(agent) as client:
        assert client.post("/incidents", json=body).status_code == 422
    assert agent.asked == []
    assert rows(database_url, "SELECT * FROM incidents") == []


def test_every_action_is_in_the_audit_log_in_order(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent()) as client:
        incident_id = create(client)
        client.get("/incidents")
        client.get(f"/incidents/{incident_id}")
        client.get(f"/incidents/{uuid4()}")
    assert actions(database_url) == [
        "incident.created",
        "diagnosis.started",
        "proposal.stored",
        "diagnosis.finished",
        "incident.listed",
        "incident.viewed",
        "incident.not_found",
    ]
    entries = rows(database_url, "SELECT * FROM audit_log ORDER BY id")
    assert {e["actor"] for e in entries} == {"ida"}
    assert entries[0]["incident_id"] == incident_id and entries[0]["details"] == {
        "pr": 8
    }
    stored = entries[2]["details"]
    assert stored["outcome"] == "proposed" and len(stored["diff_sha256"]) == 64
    # A viewing of a missing incident is not tied to a row that does not exist
    assert entries[-1]["incident_id"] is None


def test_a_crashing_agent_is_a_failed_incident_without_its_message(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent(RuntimeError(f"boom {SECRET}"))) as client:
        response = client.post("/incidents", json={"pr_number": 8})
        assert response.status_code == 502
        detail = response.json()["detail"]
        assert detail["status"] == "failed"
        incident = client.get(f"/incidents/{detail['incident_id']}").json()
    assert incident["status"] == "failed" and incident["proposals"] == []
    assert "RuntimeError" in incident["reason"]
    everything = str(rows(database_url, "SELECT * FROM audit_log")) + response.text
    assert SECRET not in everything and "boom" not in everything
    assert actions(database_url)[:3] == [
        "incident.created",
        "diagnosis.started",
        "diagnosis.failed",
    ]


def test_a_malformed_record_is_a_failed_incident(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent({"outcome": "proposed"})) as client:
        response = client.post("/incidents", json={"pr_number": 8})
    assert response.status_code == 502
    assert rows(database_url, "SELECT status FROM incidents") == [{"status": "failed"}]


def test_no_audit_means_no_action(
    make: Callable[..., TestClient],
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise psycopg.OperationalError("audit is down")

    agent = Agent()
    monkeypatch.setattr(store, "audit", broken)
    with make(agent) as client:
        assert client.post("/incidents", json={"pr_number": 8}).status_code == 500
        assert client.get("/incidents").status_code == 500
    # The incident was rolled back together with its missing audit row
    assert rows(database_url, "SELECT * FROM incidents") == []
    assert agent.asked == []


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET action = 'x'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ],
)
def test_the_audit_log_cannot_be_changed(database_url: str, statement: str) -> None:
    with connect(database_url) as connection:
        store.audit(connection, "something", actor="test")
    with (
        pytest.raises(psycopg.errors.RaiseException, match="append-only"),
        connect(database_url) as connection,
    ):
        connection.execute(statement)  # type: ignore[arg-type]
    assert actions(database_url) == ["something"]


def test_the_schema_can_be_created_twice(database_url: str) -> None:
    init_db(database_url)
    init_db(database_url)
    names = rows(
        database_url,
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1",
    )
    assert [n["tablename"] for n in names] == [
        "approvals",
        "audit_log",
        "executions",
        "incidents",
        "model_calls",
        "proposals",
        "sessions",
        "users",
    ]


def test_there_is_no_way_to_execute(make: Callable[..., TestClient]) -> None:
    # A new route must be added here on purpose. Execution is M5
    with make(Agent()) as client:
        routes = {
            (method, route.path)
            for route in client.app.routes  # type: ignore[attr-defined]
            for method in getattr(route, "methods", set())
            if route.path.startswith("/incidents")
        }
    assert routes == {
        ("POST", "/incidents"),
        ("GET", "/incidents"),
        ("GET", "/incidents/{incident_id}"),
        ("GET", "/incidents/{incident_id}/audit"),
        ("GET", "/incidents/{incident_id}/events"),
        ("POST", "/incidents/{incident_id}/approve"),
        ("POST", "/incidents/{incident_id}/reject"),
        # Runs the agent again; it never approves or executes anything
        ("POST", "/incidents/{incident_id}/rerun"),
    }


def test_audit_endpoint_returns_the_history_of_one_incident(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent()) as client:
        first, other = create(client), create(client, pr=9)
        entries = client.get(f"/incidents/{first}/audit").json()
        again = client.get(f"/incidents/{first}/audit").json()
    assert [e["id"] for e in entries] == sorted(e["id"] for e in entries)
    assert entries
    assert all(e["actor"] for e in entries)
    # Reading the history is itself recorded, and nothing of another incident leaks
    assert "incident.audit_viewed" in {e["action"] for e in again}
    assert str(other) not in str(entries)


def test_audit_endpoint_needs_a_token_and_an_existing_incident(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent()) as client:
        assert client.get(f"/incidents/{create(client)}/audit").status_code == 200
        assert client.get(f"/incidents/{uuid4()}/audit").status_code == 404
        client.headers.pop("Authorization")
        assert client.get(f"/incidents/{uuid4()}/audit").status_code == 401


def test_list_and_detail_show_the_runbook_of_the_newest_proposal(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent()) as client:
        incident = create(client)
        [listed] = client.get("/incidents").json()
        detail = client.get(f"/incidents/{incident}").json()
    assert listed["runbook_id"] == detail["runbook_id"] == "RB-003"


def test_me_tells_who_and_which_role_and_needs_a_token(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent()) as client:
        assert client.get("/me").json() == {
            "name": "ida",
            "role": "investigator",
            "via": "token",
        }
        client.headers.pop("Authorization")
        assert client.get("/me").status_code == 401
    assert "session.checked" in actions(database_url)
