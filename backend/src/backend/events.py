"""Live updates of one incident as Server-Sent Events (SSE).

The stream only reads: it looks at the database once a second and sends what
changed. Three kinds of event:
  state  the incident's status and execution, whenever they change
  audit  one new audit row (its id is the SSE id, so a client that reconnects
         can say where it stopped)
  (a comment line now and then, so that proxies keep the connection open)
"""

import json
import time
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID

import psycopg
from fastapi.encoders import jsonable_encoder

from backend import store
from backend.db import connect

HEARTBEAT_SECONDS = 15.0
EXECUTION_FIELDS = (
    "status",
    "branch",
    "pr_number",
    "pr_url",
    "fix_sha",
    "ci_state",
    "error_code",
    "merge_sha",
    "target_ci_state",
)


def sse(event: str, data: Any, event_id: int | None = None) -> str:
    """One SSE message. The JSON has no newlines, so one data line is enough."""
    lines = [f"event: {event}"]
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"data: {json.dumps(jsonable_encoder(data), separators=(',', ':'))}")
    return "\n".join(lines) + "\n\n"


def state_of(incident: dict[str, Any]) -> dict[str, Any]:
    execution = incident.get("execution")
    return {
        "status": incident["status"],
        "reason": incident["reason"],
        "execution": {k: execution[k] for k in EXECUTION_FIELDS} if execution else None,
    }


def latest_audit_id(url: str, incident_id: UUID) -> int:
    with connect(url) as connection:
        row = connection.execute(
            "SELECT COALESCE(MAX(id), 0) AS id FROM audit_log WHERE incident_id = %s",
            (incident_id,),
        ).fetchone()
    assert row is not None
    return int(row["id"])


def read_changes(
    url: str, incident_id: UUID, after: int
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    with connect(url) as connection:
        # One snapshot for all the reads. Each statement of the default isolation
        # level sees its own, so a change that commits in between gave a state that
        # never existed (the old status with the new execution)
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        incident = store.get_incident(connection, incident_id)
        rows = connection.execute(
            "SELECT id, time, actor, action, details FROM audit_log"
            " WHERE incident_id = %s AND id > %s ORDER BY id",
            (incident_id, after),
        ).fetchall()
    return (state_of(incident) if incident else None), rows


def event_stream(
    url: str,
    incident_id: UUID,
    after: int,
    *,
    poll_seconds: float,
    lifetime_seconds: float,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[str]:
    """Runs until the lifetime is over; the browser then reconnects by itself
    and says where it stopped, so a long-lived connection is never needed."""
    started = last_sent = clock()
    last_state: str | None = None
    yield "retry: 2000\n\n"
    while clock() - started < lifetime_seconds:
        state, rows = read_changes(url, incident_id, after)
        if state is not None:
            text = json.dumps(jsonable_encoder(state), sort_keys=True)
            if text != last_state:
                last_state = text
                yield sse("state", state)
                last_sent = clock()
        for row in rows:
            after = row["id"]
            yield sse("audit", row, event_id=row["id"])
            last_sent = clock()
        if clock() - last_sent >= HEARTBEAT_SECONDS:
            yield ": ping\n\n"
            last_sent = clock()
        sleep(poll_seconds)
