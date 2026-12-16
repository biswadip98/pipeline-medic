"""All SQL lives here. Every function takes the connection, so that one request
can do its work and write its audit rows in one transaction."""

import hashlib
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID

import psycopg
from agent.reasons import valid_code
from psycopg.types.json import Jsonb

# The actor of a request whose token was missing or wrong
UNKNOWN = "unknown"
TOKEN_PREFIX = "pm_"
SESSION_PREFIX = "pms_"
SESSION_HOURS = 8
# Listed one by one: the incident's created_by is the creator's name, not an id
INCIDENT_COLUMNS = (
    "i.id, i.pr_number, i.head_sha, i.status, i.reason, i.reason_code,"
    " i.created_at, i.updated_at,"
    " u.name AS created_by,"
    " (SELECT p.runbook_id FROM proposals p WHERE p.incident_id = i.id"
    " ORDER BY p.created_at DESC, p.id LIMIT 1) AS runbook_id"
)


def audit(
    connection: psycopg.Connection,
    action: str,
    incident_id: UUID | None = None,
    *,
    actor: str,
    **details: Any,
) -> None:
    """Record one action. If this fails, the request fails with it."""
    connection.execute(
        "INSERT INTO audit_log (actor, action, incident_id, details)"
        " VALUES (%s, %s, %s, %s)",
        (actor, action, incident_id, Jsonb(details)),
    )


def hash_token(token: str) -> str:
    # A plain hash is enough: the token is 256 random bits, so there is nothing to guess
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def create_user(connection: psycopg.Connection, name: str, role: str) -> str:
    """Add a user and return their token. This is the only time it exists in clear."""
    token = new_token()
    connection.execute(
        "INSERT INTO users (name, role, token_hash) VALUES (%s, %s, %s)",
        (name, role, hash_token(token)),
    )
    return token


def find_user(connection: psycopg.Connection, token: str) -> dict[str, Any] | None:
    """The user of an API token, or of a session that has not expired (database clock)."""
    hashed = hash_token(token)
    return connection.execute(
        "SELECT id, name, role, 'token' AS via FROM users WHERE token_hash = %s"
        " UNION ALL"
        " SELECT u.id, u.name, u.role, 'github' AS via FROM sessions s JOIN users u ON u.id = s.user_id"
        " WHERE s.token_hash = %s AND s.expires_at > now()"
        " LIMIT 1",
        (hashed, hashed),
    ).fetchone()


def link_github(
    connection: psycopg.Connection, name: str, github_id: int, github_login: str
) -> bool:
    """Tie a user to one GitHub account. False if there is no such user."""
    done = connection.execute(
        "UPDATE users SET github_id = %s, github_login = %s WHERE name = %s"
        " RETURNING id",
        (github_id, github_login, name),
    ).fetchone()
    return done is not None


def find_user_by_github(
    connection: psycopg.Connection, github_id: int
) -> dict[str, Any] | None:
    return connection.execute(
        "SELECT id, name, role FROM users WHERE github_id = %s", (github_id,)
    ).fetchone()


def create_session(connection: psycopg.Connection, user_id: UUID) -> dict[str, Any]:
    """A new session token (shown once) and when it ends. Old sessions are cleared out."""
    token = SESSION_PREFIX + secrets.token_urlsafe(32)
    connection.execute("DELETE FROM sessions WHERE expires_at <= now()")
    row = connection.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at)"
        " VALUES (%s, %s, now() + make_interval(hours => %s)) RETURNING expires_at",
        (hash_token(token), user_id, SESSION_HOURS),
    ).fetchone()
    assert row is not None
    return {"token": token, "expires_at": row["expires_at"]}


def delete_session(connection: psycopg.Connection, token: str) -> None:
    connection.execute(
        "DELETE FROM sessions WHERE token_hash = %s", (hash_token(token),)
    )


def create_incident(
    connection: psycopg.Connection, pr_number: int, created_by: UUID
) -> UUID:
    row = connection.execute(
        "INSERT INTO incidents (pr_number, status, created_by)"
        " VALUES (%s, 'running', %s) RETURNING id",
        (pr_number, created_by),
    ).fetchone()
    assert row is not None
    return row["id"]


def finish_incident(
    connection: psycopg.Connection,
    incident_id: UUID,
    status: str,
    reason: str,
    head_sha: str | None,
    reason_code: str | None = None,
) -> None:
    connection.execute(
        "UPDATE incidents SET status = %s, reason = %s, reason_code = %s,"
        " head_sha = %s, updated_at = now() WHERE id = %s",
        (status, reason, reason_code, head_sha, incident_id),
    )


def reason_code_of(record: dict[str, Any]) -> str | None:
    """The record's reason code: none for a fix, a known code for everything else.

    The record may come from another system (the cloud agent), so a missing or
    unknown code is stored as "unknown" instead of being trusted.
    """
    return (
        None
        if record["outcome"] == "proposed"
        else valid_code(record.get("reason_code"))
    )


def incidents_for_pr(
    connection: psycopg.Connection, pr_number: int, limit: int = 20
) -> list[dict[str, Any]]:
    return connection.execute(
        f"SELECT {INCIDENT_COLUMNS} FROM incidents i"
        " LEFT JOIN users u ON u.id = i.created_by"
        " WHERE i.pr_number = %s ORDER BY i.created_at DESC, i.id LIMIT %s",
        (pr_number, limit),
    ).fetchall()


def diff_hash(proposal: dict[str, Any] | None) -> str | None:
    """A fingerprint of the exact diff, for the approval step later (D5)."""
    diff = (proposal or {}).get("fix_diff") or ""
    return hashlib.sha256(diff.encode()).hexdigest() if diff.strip() else None


def add_proposal(
    connection: psycopg.Connection,
    incident_id: UUID,
    record: dict[str, Any],
    requested_by: UUID | None = None,
) -> UUID:
    proposal = record["proposal"]
    row = connection.execute(
        "INSERT INTO proposals (incident_id, outcome, status, reason, runbook_id,"
        " head_sha, proposal, diff_sha256, guardrail_failures, matches, files_read,"
        " signature, past_incidents, requested_by, trace_id, reason_code)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " RETURNING id",
        (
            incident_id,
            record["outcome"],
            "blocked" if record["outcome"] == "rejected" else record["outcome"],
            record["reason"],
            record["runbook_id"],
            record["head_sha"],
            Jsonb(proposal),
            diff_hash(proposal),
            Jsonb(record["guardrail_failures"]),
            Jsonb(record["matches"]),
            Jsonb(record["files_read"]),
            record.get("signature"),
            Jsonb(record.get("past_incidents", [])),
            requested_by,
            record.get("trace_id"),
            reason_code_of(record),
        ),
    ).fetchone()
    assert row is not None
    return row["id"]


def add_model_calls(
    connection: psycopg.Connection,
    incident_id: UUID,
    proposal_id: UUID,
    calls: list[dict[str, Any]],
) -> None:
    """The agent's record of each model call (agent.usage.ModelCall)."""
    for call in calls:
        connection.execute(
            "INSERT INTO model_calls (incident_id, proposal_id, provider, model,"
            " attempt, ok, prompt_tokens, completion_tokens, latency_ms, cost_usd)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                incident_id,
                proposal_id,
                call["provider"],
                call["model"],
                call["attempt"],
                call["ok"],
                call["prompt_tokens"],
                call["completion_tokens"],
                call["latency_ms"],
                call["cost_usd"],
            ),
        )


def usage_of(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals for one incident. The cost counts priced calls only and says how many were not."""
    priced = [c["cost_usd"] for c in calls if c["cost_usd"] is not None]
    return {
        "calls": len(calls),
        "prompt_tokens": sum(c["prompt_tokens"] or 0 for c in calls),
        "completion_tokens": sum(c["completion_tokens"] or 0 for c in calls),
        "latency_ms": sum(c["latency_ms"] for c in calls),
        "cost_usd": float(sum(priced)) if priced else None,
        "unpriced_calls": len(calls) - len(priced),
    }


def list_incidents(
    connection: psycopg.Connection, limit: int, offset: int
) -> list[dict[str, Any]]:
    return connection.execute(
        f"SELECT {INCIDENT_COLUMNS} FROM incidents i"
        " LEFT JOIN users u ON u.id = i.created_by"
        " ORDER BY i.created_at DESC, i.id LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def get_incident(
    connection: psycopg.Connection,
    incident_id: UUID,
    ttl: timedelta | None = None,
) -> dict[str, Any] | None:
    """The incident with its history. With `ttl`, each proposal also says when its
    approval window ends and whether it has (database clock, like the approval)."""
    incident = connection.execute(
        f"SELECT {INCIDENT_COLUMNS} FROM incidents i"
        " LEFT JOIN users u ON u.id = i.created_by WHERE i.id = %s",
        (incident_id,),
    ).fetchone()
    if incident is None:
        return None
    incident["proposals"] = connection.execute(
        "SELECT *, created_at + %(ttl)s AS expires_at,"
        " (status = 'proposed' AND now() - created_at > %(ttl)s) AS expired"
        " FROM proposals WHERE incident_id = %(id)s ORDER BY created_at, id",
        {"ttl": ttl or timedelta(0), "id": incident_id},
    ).fetchall()
    if ttl is None:
        for row in incident["proposals"]:
            row["expires_at"], row["expired"] = None, False
    incident["model_calls"] = connection.execute(
        "SELECT id, proposal_id, provider, model, attempt, ok, prompt_tokens,"
        " completion_tokens, latency_ms, cost_usd::float8 AS cost_usd, created_at"
        " FROM model_calls WHERE incident_id = %s ORDER BY id",
        (incident_id,),
    ).fetchall()
    incident["usage"] = usage_of(incident["model_calls"])
    incident["decisions"] = decisions(connection, incident_id)
    incident["execution"] = connection.execute(
        "SELECT id, status, branch, pr_number, pr_url, fix_sha, ci_state, error_code,"
        " merge_sha, target_ci_state, created_at, updated_at FROM executions WHERE incident_id = %s",
        (incident_id,),
    ).fetchone()
    return incident


def decisions(
    connection: psycopg.Connection, incident_id: UUID
) -> list[dict[str, Any]]:
    return connection.execute(
        "SELECT a.id, a.proposal_id, a.incident_id, a.decision, u.name AS approver,"
        " a.approver_role, a.proposal_hash, a.head_sha, a.reason, a.created_at"
        " FROM approvals a JOIN users u ON u.id = a.approver_id"
        " WHERE a.incident_id = %s ORDER BY a.created_at, a.id",
        (incident_id,),
    ).fetchall()


def incident_audit(
    connection: psycopg.Connection, incident_id: UUID
) -> list[dict[str, Any]]:
    """The history of one incident, oldest first, for the dashboard timeline."""
    return connection.execute(
        "SELECT id, time, actor, action, details FROM audit_log"
        " WHERE incident_id = %s ORDER BY id",
        (incident_id,),
    ).fetchall()


def audit_entries(connection: psycopg.Connection) -> list[dict[str, Any]]:
    """Oldest first. Used by tests and, later, the dashboard."""
    return connection.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
