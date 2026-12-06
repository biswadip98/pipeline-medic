"""Tokens, roles and the approval rules, on a real test database with a fake agent
and a fake "newest commit of the PR"."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from backend.app import approval_ttl
from backend.db import connect
from fastapi.testclient import TestClient
from support import SHA, Agent, actions, add_user, create, record, rows

from backend import store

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
def world(make: Callable[..., TestClient], database_url: str) -> World:
    head = Head()
    client = make(Agent(), live_head=head)
    tokens = {n: add_user(database_url, n, r) for n, r in ROLES.items()}
    tokens["ida"] = {"Authorization": client.headers["Authorization"]}
    incident = UUID(client.post("/incidents", json={"pr_number": 8}).json()["id"])
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    head.asked.clear()
    return World(
        client,
        database_url,
        head,
        incident,
        proposal["id"],
        proposal["diff_sha256"],
        tokens,
    )


# ---- tokens and roles


def test_tokens_are_kept_hashed(world: World) -> None:
    token = world.tokens["bob"]["Authorization"].removeprefix("Bearer ")
    dump = str(rows(world.url, "SELECT * FROM users")) + str(
        rows(world.url, "SELECT * FROM audit_log")
    )
    assert token not in dump and token.startswith("pm_")


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer pm_wrong"}, {"Authorization": "Basic abc"}],
)
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/incidents"),
        ("GET", f"/incidents/{uuid4()}"),
        ("POST", "/incidents"),
        ("POST", f"/incidents/{uuid4()}/approve"),
        ("POST", f"/incidents/{uuid4()}/reject"),
    ],
)
def test_every_endpoint_needs_a_valid_token(
    world: World, method: str, path: str, headers: dict[str, str]
) -> None:
    # An empty body: the token is checked before the body, so it is a 401, not a 422
    anonymous = TestClient(world.client.app, raise_server_exceptions=False)
    response = anonymous.request(method, path, json={}, headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    failed = rows(world.url, "SELECT * FROM audit_log WHERE action = 'auth.failed'")
    assert failed[-1]["actor"] == "unknown" and failed[-1]["details"]["path"] == path


@pytest.mark.parametrize(
    ("who", "can_read", "can_create"),
    [
        ("vera", True, False),
        ("ida", True, True),
        ("bob", True, True),
        ("ada", True, True),
    ],
)
def test_reading_and_creating_by_role(
    world: World, who: str, can_read: bool, can_create: bool
) -> None:
    headers = world.tokens[who]
    assert (
        world.client.get("/incidents", headers=headers).status_code == 200
    ) is can_read
    response = world.client.post("/incidents", json={"pr_number": 9}, headers=headers)
    assert (response.status_code == 201) is can_create
    if not can_create:
        assert response.status_code == 403


def test_a_forbidden_request_never_reaches_the_agent(
    make: Callable[..., TestClient], database_url: str
) -> None:
    agent = Agent()
    with make(agent) as client:
        viewer = add_user(database_url, "vera", "viewer")
        assert (
            client.post("/incidents", json={"pr_number": 8}, headers=viewer).status_code
            == 403
        )
    assert agent.asked == []
    assert rows(database_url, "SELECT * FROM incidents") == []
    [denied] = rows(
        database_url, "SELECT * FROM audit_log WHERE action = 'auth.forbidden'"
    )
    assert denied["actor"] == "vera" and denied["details"]["role"] == "viewer"


@pytest.mark.parametrize("who", ["vera", "ida", "ada"])
def test_only_an_approver_can_decide(world: World, who: str) -> None:
    assert world.approve(who).status_code == 403
    assert world.reject(who).status_code == 403
    assert world.head.asked == []
    assert world.detail()["status"] == "proposed"


# ---- approving


def test_an_approver_approves_the_exact_proposal(world: World) -> None:
    response = world.approve("bob")
    assert response.status_code == 201
    approval = response.json()
    assert approval["decision"] == "approved" and approval["approver"] == "bob"
    assert approval["approver_role"] == "approver"
    assert approval["proposal_hash"] == world.diff_hash and approval["head_sha"] == SHA
    assert world.head.asked == [8]
    detail = world.detail()
    assert detail["status"] == "approved"
    assert detail["proposals"][0]["status"] == "approved"
    assert detail["decisions"] == [approval]
    entry = rows(
        world.url, "SELECT * FROM audit_log WHERE action = 'proposal.approved'"
    )[0]
    assert entry["actor"] == "bob" and entry["incident_id"] == world.incident
    assert entry["details"]["proposal_hash"] == world.diff_hash
    assert entry["details"]["head_sha"] == SHA


def test_approving_twice_returns_the_same_approval(world: World) -> None:
    first = world.approve("bob")
    second = world.approve("bob")
    third = world.approve("carl")  # even someone else gets the existing one
    assert (first.status_code, second.status_code, third.status_code) == (201, 200, 200)
    assert first.json() == second.json() == third.json()
    assert len(rows(world.url, "SELECT * FROM approvals")) == 1
    assert "proposal.approval_repeated" in actions(world.url)


def test_two_approvals_at_once_make_one(
    make: Callable[..., TestClient], database_url: str
) -> None:
    head = Head(delay=0.3)
    client = make(Agent(), live_head=head)
    tokens = {n: add_user(database_url, n, "approver") for n in ("bob", "carl")}
    incident = create(client)
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    body = {
        "proposal_id": str(proposal["id"]),
        "proposal_hash": proposal["diff_sha256"],
    }

    def go(name: str) -> tuple[int, str]:
        response = TestClient(client.app).post(
            f"/incidents/{incident}/approve", json=body, headers=tokens[name]
        )
        return response.status_code, response.json()["id"]

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(go, tokens))
    assert sorted(code for code, _ in results) == [200, 201]
    assert results[0][1] == results[1][1]
    assert len(rows(database_url, "SELECT * FROM approvals")) == 1
    assert len(head.asked) == 1


def assert_refused(world: World, response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert rows(world.url, "SELECT * FROM approvals") == []
    assert world.detail()["status"] == "proposed"
    refusal = rows(
        world.url, "SELECT * FROM audit_log WHERE action = 'approval.refused'"
    )
    assert refusal[-1]["details"]["code"] == code and refusal[-1]["actor"] == "bob"


@pytest.mark.parametrize("hash", ["0" * 64, "a" * 64])
def test_a_wrong_hash_is_refused_before_github_is_asked(
    world: World, hash: str
) -> None:
    assert_refused(world, world.approve(hash=hash), 409, "hash_mismatch")
    assert world.head.asked == []


@pytest.mark.parametrize("hash", ["", "abc", "Z" * 64, "A" * 64, "a" * 65])
def test_a_malformed_hash_is_a_422(world: World, hash: str) -> None:
    response = world.client.post(
        f"/incidents/{world.incident}/approve",
        json={"proposal_id": str(world.proposal), "proposal_hash": hash},
        headers=world.tokens["bob"],
    )
    assert response.status_code == 422 and world.head.asked == []


def test_a_diff_changed_in_the_database_cannot_be_approved(world: World) -> None:
    # Both the stored fingerprint and the stored diff must agree with the hash
    with connect(world.url) as connection:
        connection.execute(
            "UPDATE proposals SET proposal = jsonb_set(proposal, '{fix_diff}', '\"evil\"')"
        )
    assert_refused(world, world.approve(), 409, "hash_mismatch")


def test_an_old_proposal_is_refused(world: World) -> None:
    world.age(31)
    assert_refused(world, world.approve(), 409, "expired")
    assert world.head.asked == []


def test_a_fresh_enough_proposal_is_accepted(world: World) -> None:
    world.age(29)
    assert world.approve().status_code == 201


def test_the_expiry_can_be_set(
    make: Callable[..., TestClient], database_url: str
) -> None:
    head = Head()
    client = make(Agent(), live_head=head, approval_ttl_minutes=5)
    bob = add_user(database_url, "bob", "approver")
    incident = create(client)
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    with connect(database_url) as connection:
        connection.execute("UPDATE proposals SET created_at = now() - interval '6 min'")
    response = client.post(
        f"/incidents/{incident}/approve",
        json={
            "proposal_id": str(proposal["id"]),
            "proposal_hash": proposal["diff_sha256"],
        },
        headers=bob,
    )
    assert response.json()["detail"]["code"] == "expired"


def test_the_expiry_setting() -> None:
    assert approval_ttl(None).total_seconds() == 30 * 60
    assert approval_ttl("").total_seconds() == 30 * 60
    assert approval_ttl("2").total_seconds() == 120
    for bad in ("0", "-5", "soon"):
        with pytest.raises(ValueError):
            approval_ttl(bad)


def test_a_pr_with_a_new_commit_is_refused(world: World) -> None:
    world.head.answer = OTHER_SHA
    assert_refused(world, world.approve(), 409, "pr_changed")
    entry = rows(
        world.url, "SELECT * FROM audit_log WHERE action = 'approval.refused'"
    )[-1]
    assert entry["details"]["live_sha"] == OTHER_SHA


def test_if_github_cannot_be_asked_nothing_is_approved(world: World) -> None:
    world.head.answer = RuntimeError("gh: boom")
    assert_refused(world, world.approve(), 502, "head_unavailable")
    # Only the type of the error is kept, as for a failed agent run
    assert "boom" not in str(rows(world.url, "SELECT * FROM audit_log"))


def test_the_person_who_started_the_incident_cannot_approve_it(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = make(Agent(), live_head=Head())
    alice = add_user(database_url, "alice", "approver")
    bob = add_user(database_url, "bob", "approver")
    # An approver may start an incident, and then it is not theirs to approve
    response = client.post("/incidents", json={"pr_number": 8}, headers=alice)
    incident = response.json()["id"]
    assert response.json()["created_by"] == "alice"
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    body = {
        "proposal_id": str(proposal["id"]),
        "proposal_hash": proposal["diff_sha256"],
    }
    own = client.post(f"/incidents/{incident}/approve", json=body, headers=alice)
    assert own.status_code == 403 and own.json()["detail"]["code"] == "own_incident"
    assert rows(database_url, "SELECT * FROM approvals") == []
    assert (
        client.post(
            f"/incidents/{incident}/approve", json=body, headers=bob
        ).status_code
        == 201
    )


def test_an_unknown_proposal_or_one_of_another_incident_is_404(
    world: World, database_url: str
) -> None:
    assert world.approve(proposal=uuid4()).status_code == 404
    other = create(world.client)
    [_, second] = rows(database_url, "SELECT id FROM proposals ORDER BY created_at")
    response = world.client.post(
        f"/incidents/{other}/approve",
        json={"proposal_id": str(world.proposal), "proposal_hash": world.diff_hash},
        headers=world.tokens["bob"],
    )
    assert response.status_code == 404 and second["id"] != world.proposal
    assert rows(world.url, "SELECT * FROM approvals") == []


@pytest.mark.parametrize("outcome", ["escalated", "rejected"])
def test_only_a_proposed_fix_can_be_approved(
    make: Callable[..., TestClient], database_url: str, outcome: str
) -> None:
    client = make(Agent(record(outcome)), live_head=Head())
    bob = add_user(database_url, "bob", "approver")
    incident = create(client)
    [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
    response = client.post(
        f"/incidents/{incident}/approve",
        json={"proposal_id": str(proposal["id"]), "proposal_hash": "a" * 64},
        headers=bob,
    )
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "not_proposed"
    )
    assert rows(database_url, "SELECT * FROM approvals") == []


def test_extra_fields_are_refused(world: World) -> None:
    response = world.client.post(
        f"/incidents/{world.incident}/approve",
        json={
            "proposal_id": str(world.proposal),
            "proposal_hash": world.diff_hash,
            "x": 1,
        },
        headers=world.tokens["bob"],
    )
    assert response.status_code == 422


# ---- rejecting


def test_an_approver_rejects_with_a_reason(world: World) -> None:
    response = world.reject("bob", "wrong service")
    assert response.status_code == 201
    decision = response.json()
    assert decision["decision"] == "rejected" and decision["reason"] == "wrong service"
    detail = world.detail()
    assert (
        detail["status"] == "declined"
        and detail["proposals"][0]["status"] == "rejected"
    )
    # The reason is free text from a person: it is stored, but not copied to the log
    entry = rows(
        world.url, "SELECT * FROM audit_log WHERE action = 'proposal.rejected'"
    )[0]
    assert entry["actor"] == "bob" and "wrong service" not in str(entry["details"])


def test_rejecting_twice_returns_the_same_decision(world: World) -> None:
    first, second = world.reject("bob", "no"), world.reject("carl", "still no")
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json() == second.json()
    assert len(rows(world.url, "SELECT * FROM approvals")) == 1


def test_a_rejected_proposal_cannot_be_approved(world: World) -> None:
    world.reject()
    response = world.approve("carl")
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "not_proposed"
    )
    assert world.head.asked == []


def test_an_approved_proposal_cannot_be_rejected(world: World) -> None:
    world.approve()
    response = world.reject("carl")
    assert (
        response.status_code == 409
        and response.json()["detail"]["code"] == "already_decided"
    )
    assert world.detail()["status"] == "approved"


@pytest.mark.parametrize("reason", ["", "   ", "x" * 1001, 5, None])
def test_a_reason_is_needed(world: World, reason: Any) -> None:
    assert world.reject(reason=reason).status_code == 422


def test_rejecting_a_missing_incident_or_an_escalation(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = make(Agent(record("escalated")), live_head=Head())
    bob = add_user(database_url, "bob", "approver")
    missing = client.post(
        f"/incidents/{uuid4()}/reject", json={"reason": "x"}, headers=bob
    )
    assert missing.status_code == 404
    incident = create(client)
    nothing = client.post(
        f"/incidents/{incident}/reject", json={"reason": "x"}, headers=bob
    )
    assert (
        nothing.status_code == 409
        and nothing.json()["detail"]["code"] == "nothing_to_reject"
    )


# ---- the audit log


def test_every_decision_step_is_audited(world: World) -> None:
    world.approve("ada")  # forbidden
    world.approve(hash="0" * 64)  # refused
    world.approve()  # approved
    world.approve()  # repeated
    # The first four are the incident's own: created, started, stored, finished
    assert actions(world.url)[4:] == [
        "auth.forbidden",
        "approval.refused",
        "proposal.approved",
        "proposal.approval_repeated",
    ]


def test_no_audit_means_no_approval(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = store.audit

    def fail_on_approval(connection: Any, action: str, *a: Any, **k: Any) -> None:
        if action == "proposal.approved":
            raise RuntimeError("audit is down")
        real(connection, action, *a, **k)

    monkeypatch.setattr(store, "audit", fail_on_approval)
    assert world.approve().status_code == 500
    assert rows(world.url, "SELECT * FROM approvals") == []
    assert world.detail()["status"] == "proposed"
