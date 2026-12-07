"""An API with one incident waiting for a decision, and the fakes it needs."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from backend.db import connect
from fastapi.testclient import TestClient

from helpers.backend_support import SHA, Agent, add_user, rows

OTHER_SHA = "f" * 40


ROLES = {"vera": "viewer", "bob": "approver", "carl": "approver", "ada": "admin"}


class Head:
    """The PR's newest commit, as GitHub would say it now."""

    def __init__(self, answer: str | Exception = SHA, delay: float = 0) -> None:
        self.answer = answer
        self.delay = delay
        self.asked: list[int] = []

    def __call__(self, pr_number: int) -> str:
        self.asked.append(pr_number)
        time.sleep(self.delay)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@dataclass
class World:
    """One incident, started by ida (an investigator), waiting for a decision."""

    client: TestClient
    url: str
    head: Head
    incident: UUID
    proposal: UUID
    diff_hash: str
    tokens: dict[str, dict[str, str]]

    def approve(
        self, who: str = "bob", *, hash: str | None = None, proposal: UUID | None = None
    ) -> Any:
        body = {
            "proposal_id": str(proposal or self.proposal),
            "proposal_hash": hash or self.diff_hash,
        }
        return self.client.post(
            f"/incidents/{self.incident}/approve", json=body, headers=self.tokens[who]
        )

    def reject(self, who: str = "bob", reason: str = "not this one") -> Any:
        return self.client.post(
            f"/incidents/{self.incident}/reject",
            json={"reason": reason},
            headers=self.tokens[who],
        )

    def detail(self) -> dict[str, Any]:
        response = self.client.get(
            f"/incidents/{self.incident}", headers=self.tokens["vera"]
        )
        return response.json()

    def age(self, minutes: int) -> None:
        # Time is the database's: make the proposal older instead of waiting
        with connect(self.url) as connection:
            connection.execute(
                "UPDATE proposals SET created_at = now() - make_interval(mins => %s)",
                (minutes,),
            )


@pytest.fixture
def agent() -> Agent:
    """The fake agent behind the API. A test file may override it (for example
    with a slow one)."""
    return Agent()


@pytest.fixture
def world(make: Callable[..., TestClient], database_url: str, agent: Agent) -> World:
    head = Head()
    client = make(agent, live_head=head)
    tokens = {n: add_user(database_url, n, r) for n, r in ROLES.items()}
    tokens["ida"] = {"Authorization": client.headers["Authorization"]}
    incident = UUID(client.post("/incidents", json={"pr_number": 8}).json()["id"])
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    head.asked.clear()
    agent.asked.clear()
    return World(
        client,
        database_url,
        head,
        incident,
        proposal["id"],
        proposal["diff_sha256"],
        tokens,
    )


def rerun(world: World, who: str = "ida") -> Any:
    return world.client.post(
        f"/incidents/{world.incident}/rerun", headers=world.tokens[who]
    )
