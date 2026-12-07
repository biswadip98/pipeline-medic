"""Approve or reject a proposal. Nothing is executed here (M5).

An approval holds only if every check below passes, so that it is for this exact
diff (D5), for this exact commit (D26), by a second person, and still fresh.
Each function works inside the caller's transaction and returns a `Refusal`
instead of raising: the refusal must be audited, and an exception would roll the
audit row back with everything else.
"""

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import psycopg

from backend import store

# PR number in, the PR's newest commit out. Read live, through an MCP tool
HeadCommit = Callable[[int], str]


@dataclass(frozen=True)
class User:
    id: UUID
    name: str
    role: str
    # How this request proved who it is: an API "token" or a "github" session
    via: str = "token"


@dataclass(frozen=True)
class Refusal:
    status: int
    code: str
    message: str


# What a person may be told. Never text from the model, a log or a PR
MESSAGES = {
    "not_found": "no such proposal for this incident",
    "not_proposed": "this proposal is not waiting for a decision",
    "hash_mismatch": "the hash is not the hash of the stored diff",
    "own_incident": "you started this incident, so someone else must approve it",
    "expired": "this proposal is too old to approve; run the incident again",
    "pr_changed": "the pull request has a new commit; run the incident again",
    "head_unavailable": "could not check the pull request's newest commit",
    "already_decided": "this proposal was already approved",
    "nothing_to_reject": "this incident has no proposal to reject",
    "incident_not_found": "no such incident",
    "running": "the agent is already running for this incident",
    "not_rerunnable": "only an incident whose proposal expired, was declined or failed can be run again",
}
STATUS = {
    "not_found": 404,
    "incident_not_found": 404,
    "own_incident": 403,
    "head_unavailable": 502,
}


def _refuse(
    connection: psycopg.Connection,
    action: str,
    incident_id: UUID,
    actor: str,
    code: str,
    **details: Any,
) -> Refusal:
    store.audit(connection, action, incident_id, actor=actor, code=code, **details)
    return Refusal(STATUS.get(code, 409), code, MESSAGES[code])


def _decision(connection: psycopg.Connection, proposal_id: UUID) -> dict[str, Any]:
    row = connection.execute(
        "SELECT a.id, a.proposal_id, a.incident_id, a.decision, u.name AS approver,"
        " a.approver_role, a.proposal_hash, a.head_sha, a.reason, a.created_at"
        " FROM approvals a JOIN users u ON u.id = a.approver_id"
        " WHERE a.proposal_id = %s",
        (proposal_id,),
    ).fetchone()
    assert row is not None
    return row


def _record(
    connection: psycopg.Connection,
    proposal: dict[str, Any],
    user: User,
    decision: str,
    reason: str,
) -> dict[str, Any]:
    """Store the decision and move the proposal and its incident on, together."""
    connection.execute(
        "INSERT INTO approvals (proposal_id, incident_id, decision, approver_id,"
        " approver_role, proposal_hash, head_sha, reason)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            proposal["id"],
            proposal["incident_id"],
            decision,
            user.id,
            user.role,
            proposal["diff_sha256"],
            proposal["head_sha"],
            reason,
        ),
    )
    connection.execute(
        "UPDATE proposals SET status = %s WHERE id = %s", (decision, proposal["id"])
    )
    connection.execute(
        "UPDATE incidents SET status = %s, updated_at = now() WHERE id = %s",
        ("approved" if decision == "approved" else "declined", proposal["incident_id"]),
    )
    return _decision(connection, proposal["id"])


def approve(
    connection: psycopg.Connection,
    incident_id: UUID,
    proposal_id: UUID,
    proposal_hash: str,
    user: User,
    ttl: timedelta,
    live_head: HeadCommit,
) -> tuple[dict[str, Any], bool] | Refusal:
    """The approval and whether it is new, or a refusal."""

    def refuse(code: str, **details: Any) -> Refusal:
        return _refuse(
            connection,
            "approval.refused",
            incident_id,
            user.name,
            code,
            proposal_id=str(proposal_id),
            **details,
        )

    # The row lock makes two approvals of one proposal take turns
    proposal = connection.execute(
        "SELECT p.*, now() - p.created_at AS age, i.pr_number, i.created_by"
        " FROM proposals p JOIN incidents i ON i.id = p.incident_id"
        " WHERE p.id = %s AND p.incident_id = %s FOR UPDATE OF p",
        (proposal_id, incident_id),
    ).fetchone()
    if proposal is None:
        return refuse("not_found")
    if proposal["status"] == "approved":
        approval = _decision(connection, proposal_id)
        if not hmac.compare_digest(proposal_hash, approval["proposal_hash"]):
            return refuse("hash_mismatch")
        store.audit(
            connection,
            "proposal.approval_repeated",
            incident_id,
            actor=user.name,
            proposal_id=str(proposal_id),
            approval_id=str(approval["id"]),
        )
        return approval, False
    if proposal["status"] != "proposed":
        return refuse("not_proposed", status=proposal["status"])
    # Both: the stored fingerprint, and one made again from the stored diff, so a
    # row edited behind our back does not pass
    stored = proposal["diff_sha256"]
    if not (
        stored
        and hmac.compare_digest(proposal_hash, stored)
        and hmac.compare_digest(stored, store.diff_hash(proposal["proposal"]) or "")
    ):
        return refuse("hash_mismatch")
    # Four eyes: whoever started the incident, or asked for this run, cannot also
    # approve its fix
    if user.id in (proposal["created_by"], proposal["requested_by"]):
        return refuse("own_incident")
    if proposal["age"] > ttl:
        return refuse("expired", age_seconds=int(proposal["age"].total_seconds()))
    # Last, because it calls GitHub. Failing to check means no approval
    try:
        head = live_head(proposal["pr_number"]).strip()
    except Exception as error:  # noqa: BLE001 - any failure means "cannot tell"
        return refuse("head_unavailable", error=type(error).__name__)
    if not hmac.compare_digest(head, proposal["head_sha"]):
        return refuse("pr_changed", approved_sha=proposal["head_sha"], live_sha=head)
    approval = _record(connection, proposal, user, "approved", "")
    store.audit(
        connection,
        "proposal.approved",
        incident_id,
        actor=user.name,
        proposal_id=str(proposal_id),
        approval_id=str(approval["id"]),
        proposal_hash=proposal["diff_sha256"],
        head_sha=proposal["head_sha"],
        approver_role=user.role,
    )
    return approval, True


def reject(
    connection: psycopg.Connection, incident_id: UUID, reason: str, user: User
) -> tuple[dict[str, Any], bool] | Refusal:
    """Turn down the incident's newest proposal."""
    # Not found is its own answer, and must not be mixed up with "nothing to reject"
    if not connection.execute(
        "SELECT 1 FROM incidents WHERE id = %s", (incident_id,)
    ).fetchone():
        return _refuse(
            connection, "rejection.refused", incident_id, user.name, "not_found"
        )
    proposal = connection.execute(
        "SELECT * FROM proposals WHERE incident_id = %s"
        " ORDER BY created_at DESC, id LIMIT 1 FOR UPDATE",
        (incident_id,),
    ).fetchone()
    if proposal is None or proposal["status"] in ("escalated", "blocked"):
        return _refuse(
            connection, "rejection.refused", incident_id, user.name, "nothing_to_reject"
        )
    if proposal["status"] == "approved":
        return _refuse(
            connection, "rejection.refused", incident_id, user.name, "already_decided"
        )
    if proposal["status"] == "rejected":
        decision = _decision(connection, proposal["id"])
        store.audit(
            connection,
            "proposal.rejection_repeated",
            incident_id,
            actor=user.name,
            proposal_id=str(proposal["id"]),
        )
        return decision, False
    decision = _record(connection, proposal, user, "rejected", reason)
    # The reason is free text from a person, so the audit log keeps only its place
    store.audit(
        connection,
        "proposal.rejected",
        incident_id,
        actor=user.name,
        proposal_id=str(proposal["id"]),
        approval_id=str(decision["id"]),
        approver_role=user.role,
    )
    return decision, True
