"""Run the agent again on an incident whose proposal can no longer be approved.

Allowed only when nothing was executed and the last proposal is dead: its approval
window ended, a person declined it, or the agent run failed. A re-run never touches
an approval: it makes a new proposal, which needs its own approval (D5). Like the
approval rules, this works inside the caller's transaction and returns a `Refusal`
instead of raising, so that the refusal is audited.
"""

from datetime import timedelta
from uuid import UUID

import psycopg

from backend import store
from backend.approvals import MESSAGES, STATUS, Refusal, User


def _refuse(
    connection: psycopg.Connection,
    incident_id: UUID,
    user: User,
    code: str,
    **more: object,
) -> Refusal:
    store.audit(
        connection, "rerun.refused", incident_id, actor=user.name, code=code, **more
    )
    return Refusal(STATUS.get(code, 409), code, MESSAGES[code])


def start(
    connection: psycopg.Connection, incident_id: UUID, user: User, ttl: timedelta
) -> int | Refusal:
    """Mark the incident as running again and return its PR number, or refuse."""
    # The row lock makes two re-runs take turns: the second one sees "running"
    incident = connection.execute(
        "SELECT pr_number, status FROM incidents WHERE id = %s FOR UPDATE",
        (incident_id,),
    ).fetchone()
    if incident is None:
        return _refuse(connection, incident_id, user, "incident_not_found")
    if incident["status"] == "running":
        return _refuse(connection, incident_id, user, "running")
    newest = connection.execute(
        "SELECT id, status, now() - created_at > %s AS expired FROM proposals"
        " WHERE incident_id = %s ORDER BY created_at DESC, id LIMIT 1",
        (ttl, incident_id),
    ).fetchone()
    executed = connection.execute(
        "SELECT 1 FROM executions WHERE incident_id = %s", (incident_id,)
    ).fetchone()
    expired = (
        incident["status"] == "proposed"
        and newest is not None
        and newest["status"] == "proposed"
        and newest["expired"]
    )
    if executed or not (expired or incident["status"] in ("declined", "failed")):
        return _refuse(
            connection, incident_id, user, "not_rerunnable", status=incident["status"]
        )
    # Retire any proposal still open, so it cannot come back to life if the
    # approval window is made longer later
    retired = connection.execute(
        "UPDATE proposals SET status = 'superseded'"
        " WHERE incident_id = %s AND status = 'proposed' RETURNING id",
        (incident_id,),
    ).fetchall()
    connection.execute(
        "UPDATE incidents SET status = 'running', reason = '', updated_at = now()"
        " WHERE id = %s",
        (incident_id,),
    )
    store.audit(
        connection,
        "rerun.started",
        incident_id,
        actor=user.name,
        after="expired" if expired else incident["status"],
        superseded=[str(row["id"]) for row in retired],
    )
    store.audit(connection, "diagnosis.started", incident_id, actor=user.name)
    return incident["pr_number"]
