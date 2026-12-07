"""Run an incident again after its proposal expired or was declined."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import pytest
from backend.db import connect
from fastapi.testclient import TestClient
from support import Agent, actions, add_user, record, rows
from test_approvals import ROLES, Head, World

NEW_SHA = "f" * 40


class SlowAgent(Agent):
    def __call__(self, pr_number: int) -> dict[str, Any]:
        time.sleep(0.4)
        return super().__call__(pr_number)


@pytest.fixture
def agent() -> SlowAgent:
    return SlowAgent()


@pytest.fixture
def world(
    make: Callable[..., TestClient], database_url: str, agent: SlowAgent
) -> World:
    head = Head()
    client = make(agent, live_head=head)
    tokens = {n: add_user(database_url, n, r) for n, r in ROLES.items()}
    tokens["ida"] = {"Authorization": client.headers["Authorization"]}
    incident = UUID(client.post("/incidents", json={"pr_number": 8}).json()["id"])
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    agent.asked.clear()
    return World(
        client, database_url, head, incident, proposal["id"],
        proposal["diff_sha256"], tokens,
    )  # fmt: skip


def rerun(world: World, who: str = "ida") -> Any:
    return world.client.post(
        f"/incidents/{world.incident}/rerun", headers=world.tokens[who]
    )


def code(response: Any) -> str:
    return response.json()["detail"]["code"]


def test_an_expired_proposal_can_be_run_again(world: World, agent: SlowAgent) -> None:
    world.age(31)
    agent.result = record(head_sha=NEW_SHA)
    response = rerun(world)
    assert response.status_code == 200 and agent.asked == [8]
    detail = response.json()
    old, new = detail["proposals"]
    assert (old["status"], new["status"]) == ("superseded", "proposed")
    # The incident now follows the PR's current commit
    assert detail["status"] == "proposed" and detail["head_sha"] == NEW_SHA
    assert new["head_sha"] == NEW_SHA and new["expired"] is False
    assert actions(world.url)[-4:] == [
        "rerun.started",
        "diagnosis.started",
        "proposal.stored",
        "diagnosis.finished",
    ]


def test_the_new_proposal_needs_its_own_approval(
    world: World, agent: SlowAgent
) -> None:
    world.age(31)
    agent.result = record(head_sha=NEW_SHA)
    new = rerun(world).json()["proposals"][1]
    # The old one can never be approved, whatever the window is
    assert code(world.approve()) == "not_proposed"
    world.head.answer = NEW_SHA
    approved = world.client.post(
        f"/incidents/{world.incident}/approve",
        json={"proposal_id": new["id"], "proposal_hash": new["diff_sha256"]},
        headers=world.tokens["bob"],
    )
    assert approved.status_code == 201


def test_a_declined_incident_can_be_run_again(world: World) -> None:
    world.reject()
    response = rerun(world)
    assert response.status_code == 200
    detail = response.json()
    assert detail["status"] == "proposed"
    assert [p["status"] for p in detail["proposals"]] == ["rejected", "proposed"]
    assert len(detail["decisions"]) == 1


def test_a_fresh_proposal_cannot_be_run_again(world: World, agent: SlowAgent) -> None:
    response = rerun(world)
    assert response.status_code == 409 and code(response) == "not_rerunnable"
    assert agent.asked == []
    assert "rerun.refused" in actions(world.url)


def test_an_approved_incident_cannot_be_run_again(
    world: World, agent: SlowAgent
) -> None:
    assert world.approve().status_code == 201
    world.age(31)
    assert code(rerun(world)) == "not_rerunnable"
    assert agent.asked == []


def test_an_incident_with_an_execution_cannot_be_run_again(
    world: World, agent: SlowAgent
) -> None:
    world.reject()
    with connect(world.url) as connection:
        connection.execute(
            "INSERT INTO executions (incident_id, proposal_id, status, branch)"
            " SELECT incident_id, id, 'failed', 'fix/x' FROM proposals"
        )
    assert code(rerun(world)) == "not_rerunnable"
    assert agent.asked == []


def test_a_viewer_cannot_run_it_again(world: World, agent: SlowAgent) -> None:
    world.age(31)
    assert rerun(world, "vera").status_code == 403
    assert agent.asked == []


@pytest.mark.parametrize("who", ["ida", "bob", "ada"])
def test_investigators_approvers_and_admins_can(world: World, who: str) -> None:
    world.age(31)
    assert rerun(world, who).status_code == 200


def test_an_unknown_incident_is_404(world: World) -> None:
    response = world.client.post(f"/incidents/{UUID(int=1)}/rerun")
    assert response.status_code == 404 and code(response) == "incident_not_found"


def test_whoever_asked_for_the_run_cannot_approve_it(
    world: World, agent: SlowAgent
) -> None:
    world.age(31)
    new = rerun(world, "bob").json()["proposals"][1]
    body = {"proposal_id": new["id"], "proposal_hash": new["diff_sha256"]}
    url = f"/incidents/{world.incident}/approve"
    own = world.client.post(url, json=body, headers=world.tokens["bob"])
    assert own.status_code == 403 and code(own) == "own_incident"
    assert (
        world.client.post(url, json=body, headers=world.tokens["carl"]).status_code
        == 201
    )


def test_a_failed_run_can_be_tried_again(world: World, agent: SlowAgent) -> None:
    world.age(31)
    good = agent.result
    agent.result = RuntimeError("boom")
    assert rerun(world).status_code == 502
    assert world.detail()["status"] == "failed"
    agent.result = good
    assert rerun(world).status_code == 200
    assert world.detail()["status"] == "proposed"


def test_two_runs_at_once_make_one(world: World, agent: SlowAgent) -> None:
    world.age(31)
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda who: rerun(world, who), ["ida", "bob"])
    assert sorted([first.status_code, second.status_code]) == [200, 409]
    assert agent.asked == [8]
    assert len(world.detail()["proposals"]) == 2


def test_the_detail_says_when_the_window_ends(world: World) -> None:
    [fresh] = world.detail()["proposals"]
    assert fresh["expired"] is False and fresh["expires_at"] > fresh["created_at"]
    world.age(31)
    assert world.detail()["proposals"][0]["expired"] is True
