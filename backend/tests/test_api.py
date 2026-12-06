"""The API on a real test database, with a fake agent."""

from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from backend.app import create_app
from backend.db import connect, init_db
from backend.runner import Diagnose
from fastapi.testclient import TestClient

from backend import store

SHA = "0123456789abcdef" * 2 + "01234567"
DIFF = "--- a/services/x/a.py\n+++ b/services/x/a.py\n@@ -1 +1 @@\n-a\n+b\n"
SECRET = "ghp_" + "Zx9" * 14


def record(outcome: str = "proposed", **changes: Any) -> dict[str, Any]:
    fix = outcome in ("proposed", "rejected")
    base = {
        "pr": 8,
        "head_sha": SHA,
        "outcome": outcome,
        "reason": f"because {outcome}",
        "runbook_id": "RB-003" if fix else None,
        "matches": [{"runbook_id": "RB-003", "score": 0.9}] if fix else [],
        "files_read": ["services/x/a.py"],
        "files_not_shown": [],
        "guardrail_failures": ["too long"] if outcome == "rejected" else [],
        "proposal": {"fix_diff": DIFF, "files_changed": ["services/x/a.py"]}
        if fix
        else None,
    }
    return base | changes


class Agent:
    """A fake agent that answers with one record and remembers what it was asked."""

    def __init__(self, result: dict[str, Any] | Exception | None = None) -> None:
        self.result = record() if result is None else result
        self.asked: list[int] = []

    def __call__(self, pr_number: int) -> dict[str, Any]:
        self.asked.append(pr_number)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def make(database_url: str) -> Callable[..., TestClient]:
    def build(diagnose: Diagnose) -> TestClient:
        app = create_app(database_url, diagnose)
        # Errors become 500 answers, as they would for a real caller
        return TestClient(app, raise_server_exceptions=False)

    return build


def rows(url: str, query: str) -> list[dict[str, Any]]:
    with connect(url) as connection:
        return connection.execute(query).fetchall()  # type: ignore[arg-type]


def actions(url: str) -> list[str]:
    return [r["action"] for r in rows(url, "SELECT action FROM audit_log ORDER BY id")]


def create(client: TestClient, pr: int = 8) -> UUID:
    response = client.post("/incidents", json={"pr_number": pr})
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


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
    assert {e["actor"] for e in entries} == {"anonymous"}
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
        store.audit(connection, "something")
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
    assert [n["tablename"] for n in names] == ["audit_log", "incidents", "proposals"]


def test_there_is_no_way_to_approve_or_execute(
    make: Callable[..., TestClient],
) -> None:
    # A new route must be added here on purpose. Approval and execution are M5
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
    }
