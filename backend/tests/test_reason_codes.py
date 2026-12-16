"""Every escalation stores a reason code, and a duplicate incident is flagged (D61)."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers.backend_support import SHA, Agent, add_user, create, record, rows

OTHER = "e" * 40


@pytest.mark.parametrize("code", ["no_failed_run", "cap", "flaky", "model_error"])
def test_an_escalation_keeps_its_code_and_a_label(
    make: Callable[..., TestClient], database_url: str, code: str
) -> None:
    agent = Agent(record("escalated", reason_code=code))
    with make(agent) as client:
        incident = client.get(f"/incidents/{create(client)}").json()
        listed = client.get("/incidents").json()[0]
    assert incident["reason_code"] == code and incident["reason_label"]
    assert incident["proposals"][0]["reason_code"] == code
    assert incident["proposals"][0]["reason_label"] == incident["reason_label"]
    assert listed["reason_code"] == code
    [row] = rows(database_url, "SELECT reason_code FROM proposals")
    assert row["reason_code"] == code


def test_a_fix_has_no_code(make: Callable[..., TestClient]) -> None:
    with make(Agent(record("proposed", reason_code="cap"))) as client:
        incident = client.get(f"/incidents/{create(client)}").json()
    assert incident["reason_code"] is None and incident["reason_label"] is None


def test_a_rejected_fix_keeps_the_guardrail_code(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent(record("rejected", reason_code="guardrail"))) as client:
        assert client.get(f"/incidents/{create(client)}").json()["reason_code"] == (
            "guardrail"
        )


@pytest.mark.parametrize("given", [{}, {"reason_code": "made_up"}, {"reason_code": 7}])
def test_a_missing_or_unknown_code_is_stored_as_unknown(
    make: Callable[..., TestClient], given: dict[str, Any]
) -> None:
    # The cloud agent's answer is data from another system, and may be an older one
    with make(Agent(record("escalated", **given))) as client:
        incident = client.get(f"/incidents/{create(client)}").json()
    assert incident["reason_code"] == "unknown"


def test_a_crashed_agent_has_a_code(make: Callable[..., TestClient]) -> None:
    with make(Agent(RuntimeError("boom"))) as client:
        assert client.post("/incidents", json={"pr_number": 8}).status_code == 502
        assert client.get("/incidents").json()[0]["reason_code"] == "agent_failed"


def test_same_pr_and_commit_is_flagged_as_a_duplicate(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent(), live_head=lambda pr: SHA) as client:
        first = create(client)
        check = client.get("/pull-requests/8/incidents").json()
    assert check["head_sha"] == SHA
    assert [d["id"] for d in check["duplicates"]] == [str(first)]
    assert len(check["incidents"]) == 1


def test_a_new_commit_or_another_pr_is_not_a_duplicate(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent(), live_head=lambda pr: OTHER) as client:
        create(client)
        moved = client.get("/pull-requests/8/incidents").json()
        other = client.get("/pull-requests/9/incidents").json()
    # The earlier incident is still listed, but it is not for this commit
    assert len(moved["incidents"]) == 1 and moved["duplicates"] == []
    assert other["incidents"] == [] and other["duplicates"] == []


def test_without_the_live_commit_there_is_no_warning_and_no_error(
    make: Callable[..., TestClient],
) -> None:
    def down(pr: int) -> str:
        raise OSError("github is down")

    with make(Agent(), live_head=down) as client:
        create(client)
        check = client.get("/pull-requests/8/incidents")
    assert check.status_code == 200
    assert check.json()["head_sha"] is None and check.json()["duplicates"] == []


def test_the_check_needs_a_login_and_a_real_pr_number(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent(), live_head=lambda pr: SHA) as client:
        assert client.get("/pull-requests/0/incidents").status_code == 422
        anonymous = TestClient(client.app)
        assert anonymous.get("/pull-requests/8/incidents").status_code == 401
        viewer = add_user(database_url, "vera", "viewer")
        assert (
            client.get("/pull-requests/8/incidents", headers=viewer).status_code == 200
        )
