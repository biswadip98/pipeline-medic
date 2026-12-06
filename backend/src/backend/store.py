"""All SQL lives here. Every function takes the connection, so that one request
can do its work and write its audit rows in one transaction."""

import hashlib
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

# Nobody logs in yet (M4), so every action is by this actor
ACTOR = "anonymous"


def audit(
    connection: psycopg.Connection,
    action: str,
    incident_id: UUID | None = None,
    **details: Any,
) -> None:
    """Record one action. If this fails, the request fails with it."""
    connection.execute(
        "INSERT INTO audit_log (actor, action, incident_id, details)"
        " VALUES (%s, %s, %s, %s)",
        (ACTOR, action, incident_id, Jsonb(details)),
    )


def create_incident(connection: psycopg.Connection, pr_number: int) -> UUID:
    row = connection.execute(
        "INSERT INTO incidents (pr_number, status) VALUES (%s, 'running') RETURNING id",
        (pr_number,),
    ).fetchone()
    assert row is not None
    return row["id"]


def finish_incident(
    connection: psycopg.Connection,
    incident_id: UUID,
    status: str,
    reason: str,
    head_sha: str | None,
) -> None:
    connection.execute(
        "UPDATE incidents SET status = %s, reason = %s, head_sha = %s,"
        " updated_at = now() WHERE id = %s",
        (status, reason, head_sha, incident_id),
    )


def diff_hash(proposal: dict[str, Any] | None) -> str | None:
    """A fingerprint of the exact diff, for the approval step later (D5)."""
    diff = (proposal or {}).get("fix_diff") or ""
    return hashlib.sha256(diff.encode()).hexdigest() if diff.strip() else None


def add_proposal(
    connection: psycopg.Connection, incident_id: UUID, record: dict[str, Any]
) -> UUID:
    proposal = record["proposal"]
    row = connection.execute(
        "INSERT INTO proposals (incident_id, outcome, reason, runbook_id, head_sha,"
        " proposal, diff_sha256, guardrail_failures, matches, files_read)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            incident_id,
            record["outcome"],
            record["reason"],
            record["runbook_id"],
            record["head_sha"],
            Jsonb(proposal),
            diff_hash(proposal),
            Jsonb(record["guardrail_failures"]),
            Jsonb(record["matches"]),
            Jsonb(record["files_read"]),
        ),
    ).fetchone()
    assert row is not None
    return row["id"]


def list_incidents(
    connection: psycopg.Connection, limit: int, offset: int
) -> list[dict[str, Any]]:
    return connection.execute(
        "SELECT * FROM incidents ORDER BY created_at DESC, id LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def get_incident(
    connection: psycopg.Connection, incident_id: UUID
) -> dict[str, Any] | None:
    incident = connection.execute(
        "SELECT * FROM incidents WHERE id = %s", (incident_id,)
    ).fetchone()
    if incident is None:
        return None
    incident["proposals"] = connection.execute(
        "SELECT * FROM proposals WHERE incident_id = %s ORDER BY created_at, id",
        (incident_id,),
    ).fetchall()
    return incident


def audit_entries(connection: psycopg.Connection) -> list[dict[str, Any]]:
    """Oldest first. Used by tests and, later, the dashboard."""
    return connection.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
