"""Live updates (SSE): auth, what is sent, and reconnecting where it stopped."""

import json
import threading
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from backend.db import connect
from fastapi.testclient import TestClient
from helpers.backend_support import Agent, add_user, create

from backend import store


def parse(text: str) -> list[dict[str, Any]]:
    """The messages of an SSE body: event name, id and decoded data."""
    messages = []
    for block in text.split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in block.splitlines()
            if ": " in line and not line.startswith(":")
        )
        if "event" in fields:
            messages.append(
                {
                    "event": fields["event"],
                    "id": fields.get("id"),
                    "data": json.loads(fields["data"]),
                }
            )
    return messages


def read(client: TestClient, incident: UUID, query: str = "", **headers: str) -> str:
    with client.stream(
        "GET", f"/incidents/{incident}/events{query}", headers=headers
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert "no-cache" in r.headers["cache-control"]
        return "".join(r.iter_text())


def test_events_need_a_token_and_an_existing_incident(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent(), events_lifetime_seconds=0.3) as client:
        incident = create(client)
        assert client.get(f"/incidents/{uuid4()}/events").status_code == 404
        client.headers.pop("Authorization")
        assert client.get(f"/incidents/{incident}/events").status_code == 401


def test_a_new_stream_starts_with_the_state_and_no_old_audit_rows(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent(), events_poll_seconds=0.05, events_lifetime_seconds=0.3) as client:
        incident = create(client)
        messages = parse(read(client, incident))
    assert [m["event"] for m in messages] == ["state"]
    state = messages[0]["data"]
    assert state["status"] == "proposed" and state["execution"] is None
    with connect(database_url) as connection:
        actions = [r["action"] for r in store.incident_audit(connection, incident)]
    assert "incident.events_opened" in actions


def test_after_replays_audit_rows_with_ids_to_resume_from(
    make: Callable[..., TestClient],
) -> None:
    with make(Agent(), events_poll_seconds=0.05, events_lifetime_seconds=0.3) as client:
        incident = create(client)
        everything = [
            m
            for m in parse(read(client, incident, "?after=0"))
            if m["event"] == "audit"
        ]
        assert everything and all(m["id"] == str(m["data"]["id"]) for m in everything)
        ids = [m["data"]["id"] for m in everything]
        assert ids == sorted(ids)
        # Last-Event-ID, as a reconnecting browser sends it: only newer rows
        later = [
            m
            for m in parse(read(client, incident, **{"Last-Event-ID": str(ids[0])}))
            if m["event"] == "audit"
        ]
    # Everything newer than ids[0], including the row that the first stream's
    # own opening wrote
    assert [m["data"]["id"] for m in later][: len(ids) - 1] == ids[1:]
    assert all(m["data"]["id"] > ids[0] for m in later)
    assert later[-1]["data"]["action"] == "incident.events_opened"


def test_changes_made_while_streaming_arrive_live(
    make: Callable[..., TestClient], database_url: str
) -> None:
    with make(Agent(), events_poll_seconds=0.05, events_lifetime_seconds=1.5) as client:
        incident = create(client)

        def change() -> None:
            time.sleep(0.4)
            with connect(database_url) as connection:
                connection.execute(
                    "INSERT INTO executions (incident_id, proposal_id, status, branch)"
                    " SELECT incident_id, id, 'executing', %s FROM proposals"
                    " WHERE incident_id = %s",
                    (f"fix/incident-{incident}", incident),
                )
                connection.execute(
                    "UPDATE incidents SET status = 'executing' WHERE id = %s",
                    (incident,),
                )
                store.audit(connection, "execution.started", incident, actor="app")

        worker = threading.Thread(target=change)
        worker.start()
        messages = parse(read(client, incident))
        worker.join()
    states = [m["data"] for m in messages if m["event"] == "state"]
    assert [s["status"] for s in states] == ["proposed", "executing"]
    assert states[-1]["execution"]["status"] == "executing"
    audits = [m["data"]["action"] for m in messages if m["event"] == "audit"]
    assert audits == ["execution.started"]


def test_a_state_is_read_in_one_snapshot(
    make: Callable[..., TestClient],
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A change that commits while the incident is being read must not give a state
    that never existed (status still `proposed`, execution already there). This used
    to make the stream send a state twice, now and then, on a slow machine."""
    from backend import events

    with make(Agent()) as client:
        incident = create(client)
    original = store.decisions

    def commit_a_change_midway(connection: Any, incident_id: UUID) -> Any:
        # Runs after the incident row was read and before its execution is
        if connection.info.transaction_status != 0:
            with connect(database_url) as other:
                other.execute(
                    "INSERT INTO executions (incident_id, proposal_id, status, branch)"
                    " SELECT incident_id, id, 'executing', 'fix/x' FROM proposals"
                )
                other.execute("UPDATE incidents SET status = 'executing'")
            monkeypatch.setattr(store, "decisions", original)
        return original(connection, incident_id)

    monkeypatch.setattr(store, "decisions", commit_a_change_midway)
    state, _ = events.read_changes(database_url, incident, 0)
    assert state is not None
    # Either the state before the change, or the one after it; never a mix
    assert (state["status"], state["execution"] is None) in {
        ("proposed", True),
        ("executing", False),
    }


def test_a_quiet_stream_sends_a_ping_and_ends_after_its_lifetime(
    database_url: str,
) -> None:
    from backend import events

    now = [0.0]
    pings = [
        chunk
        for chunk in events.event_stream(
            database_url,
            uuid4(),
            0,
            poll_seconds=1,
            lifetime_seconds=40,
            sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
            clock=lambda: now[0],
        )
        if chunk.startswith(":")
    ]
    assert len(pings) == 2


def test_a_viewer_may_watch(make: Callable[..., TestClient], database_url: str) -> None:
    with make(Agent(), events_poll_seconds=0.05, events_lifetime_seconds=0.2) as client:
        incident = create(client)
        client.headers.update(add_user(database_url, "vera", "viewer"))
        assert parse(read(client, incident))[0]["event"] == "state"
