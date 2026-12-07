"""Shared by the API tests: a fake agent, users with tokens, and small queries."""

from typing import Any
from uuid import UUID

from agent.memory.model import MemoryItem, MemoryUnavailable
from backend.db import connect
from fastapi.testclient import TestClient

from backend import store

SHA = "0123456789abcdef" * 2 + "01234567"
DIFF = "--- a/services/x/a.py\n+++ b/services/x/a.py\n@@ -1 +1 @@\n-a\n+b\n"
SECRET = "ghp_" + "Zx9" * 14


def record(outcome: str = "proposed", **changes: Any) -> dict[str, Any]:
    fix = outcome in ("proposed", "rejected")
    base = {
        "pr": 8,
        "head_sha": SHA,
        "outcome": outcome,
        "reason": f"because {outcome}",
        "runbook_id": "RB-003" if fix else None,
        "matches": [{"runbook_id": "RB-003", "score": 0.9}] if fix else [],
        "files_read": ["services/x/a.py"],
        "files_not_shown": [],
        "guardrail_failures": ["too long"] if outcome == "rejected" else [],
        "proposal": {"fix_diff": DIFF, "files_changed": ["services/x/a.py"]}
        if fix
        else None,
    }
    return base | changes


class Agent:
    """A fake agent that answers with one record and remembers what it was asked."""

    def __init__(self, result: dict[str, Any] | Exception | None = None) -> None:
        self.result = record() if result is None else result
        self.asked: list[int] = []

    def __call__(self, pr_number: int) -> dict[str, Any]:
        self.asked.append(pr_number)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def add_user(url: str, name: str, role: str) -> dict[str, str]:
    with connect(url) as connection:
        token = store.create_user(connection, name, role)
    return {"Authorization": f"Bearer {token}"}


def rows(url: str, query: str) -> list[dict[str, Any]]:
    with connect(url) as connection:
        return connection.execute(query).fetchall()  # type: ignore[arg-type]


def actions(url: str) -> list[str]:
    return [r["action"] for r in rows(url, "SELECT action FROM audit_log ORDER BY id")]


def create(client: TestClient, pr: int = 8) -> UUID:
    response = client.post("/incidents", json={"pr_number": pr})
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


class FakeMemories:  # a stand-in for agent.memory.model.Memories
    def __init__(self) -> None:
        self.added: list[tuple[str, dict[str, Any]]] = []
        self.down = False

    def add(self, text: str, metadata: dict[str, Any]) -> str:
        if self.down:
            raise MemoryUnavailable("OperationalError")
        self.added.append((text, metadata))
        return f"mem-{len(self.added)}"

    def find_incident(self, incident_id: str) -> MemoryItem | None:
        for text, meta in self.added:
            if meta["incident_id"] == incident_id:
                return MemoryItem("x", text, None, meta)
        return None

    def search(self, query: str, top_k: int) -> list[MemoryItem]:
        return []

    def list(self, limit: int) -> list[MemoryItem]:
        return [
            MemoryItem(f"mem-{n}", t, None, m) for n, (t, m) in enumerate(self.added, 1)
        ]

    def delete(self, memory_id: str) -> MemoryItem | None:
        return None
