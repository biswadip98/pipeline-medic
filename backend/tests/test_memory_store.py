"""Long-term memory (D41): the real mem0 library on the test Postgres with a fake
embedder, then the executor's one write, then the admin API. No outside network."""

import hashlib
import socket
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from agent.memory.mem0_store import Mem0Memories
from agent.memory.model import MemoryItem, MemoryUnavailable
from fastapi.testclient import TestClient
from helpers.backend_support import Agent, FakeMemories, actions, add_user, rows

SECRET = "ghp_" + "Zx9" * 14
INCIDENT = "11111111-1111-4111-8111-111111111111"


class WordVectors:
    """Counts words into 384 buckets: similar texts get similar vectors."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.config = None

    def embed(self, text: str, memory_action: str | None = None) -> list[float]:
        vector = [0.0] * 384
        for word in text.lower().replace("\n", " ").split():
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 384] += 1.0
        length = sum(x * x for x in vector) ** 0.5 or 1.0
        return [x / length for x in vector]


@pytest.fixture(autouse=True)
def only_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any connection to another machine fails the test."""
    real = socket.socket.connect

    def connect_local(self: socket.socket, address: Any) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost") and not str(host).startswith(
            "/"
        ):
            raise AssertionError(f"tried to reach {host}")
        real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect_local)


@pytest.fixture
def real(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Mem0Memories]:
    # The model download is the one thing replaced; mem0 and pgvector are real
    monkeypatch.setattr(
        "mem0.utils.factory.EmbedderFactory.create",
        classmethod(lambda cls, provider, config, vector: WordVectors()),
    )
    memories = Mem0Memories(database_url)
    yield memories
    memories.close()


def test_a_memory_is_stored_in_our_postgres_exactly_as_given(
    real: Mem0Memories, database_url: str
) -> None:
    text = "service: catalog\nfailure:\n  ModuleNotFoundError httpx\nrunbook: RB-003"
    memory_id = real.add(text, {"incident_id": INCIDENT, "runbook_id": "RB-003"})
    [row] = rows(database_url, "SELECT id, payload FROM pm_memories")
    assert str(row["id"]) == memory_id
    # No model rewrote it into "facts": the text is what our code made
    assert row["payload"]["data"] == text
    assert row["payload"]["incident_id"] == INCIDENT
    assert row["payload"]["agent_id"] == "pipelinemedic"


def test_no_model_can_be_asked_and_nothing_is_sent_out(
    real: Mem0Memories,
) -> None:
    import os

    with pytest.raises(MemoryUnavailable):
        real._memory.llm.generate_response(messages=[])
    assert os.environ["MEM0_TELEMETRY"] == "False"
    # Our own directory, not ~/.mem0
    assert os.environ["MEM0_DIR"].endswith("/.cache/mem0")
    assert real._memory.config.history_db_path == ":memory:"


def test_search_finds_the_same_failure_first_and_gives_a_score(
    real: Mem0Memories,
) -> None:
    real.add("failure: ModuleNotFoundError No module named httpx", {"incident_id": "a"})
    real.add("failure: KeyError DATABASE_URL is not set", {"incident_id": "b"})
    real.add("failure: npm ERESOLVE could not resolve dependency", {"incident_id": "c"})
    found = real.search("ModuleNotFoundError No module named httpx", 2)
    assert len(found) == 2
    assert found[0].metadata["incident_id"] == "a"
    assert found[0].score is not None and found[0].score > found[1].score  # type: ignore[operator]


def test_list_find_and_delete(real: Mem0Memories) -> None:
    first = real.add("failure: one", {"incident_id": "i1"})
    real.add("failure: two", {"incident_id": "i2"})
    assert {m.metadata["incident_id"] for m in real.list(10)} == {"i1", "i2"}
    found = real.find_incident("i2")
    assert found is not None and found.text == "failure: two"
    assert real.find_incident("nobody") is None
    gone = real.delete(first)
    assert gone is not None and gone.metadata["incident_id"] == "i1"
    assert real.delete(first) is None
    assert [m.metadata["incident_id"] for m in real.list(10)] == ["i2"]


def test_a_database_that_cannot_be_reached_is_memory_unavailable() -> None:
    with pytest.raises(MemoryUnavailable):
        Mem0Memories("postgresql://nobody@127.0.0.1:1/none")


# ---- the executor writes once, and only for a resolved incident


# ---- the admin API


@pytest.fixture
def api(
    make: Callable[..., TestClient], database_url: str
) -> Callable[..., tuple[TestClient, FakeMemories]]:
    def go(role: str = "admin") -> tuple[TestClient, FakeMemories]:
        memories = FakeMemories()
        client = make(Agent(), memories=lambda: memories)
        client.headers.update(add_user(database_url, "root", role))
        return client, memories

    return go


def test_admins_list_memories_and_it_is_audited_without_the_text(
    api: Callable[..., tuple[TestClient, FakeMemories]], database_url: str
) -> None:
    client, memories = api()
    memories.added.append(
        (
            "failure: secret-ish text",
            {"incident_id": INCIDENT, "runbook_id": "RB-003", "service": "catalog"},
        )
    )
    response = client.get("/memories")
    assert response.status_code == 200
    [item] = response.json()
    assert (item["id"], item["incident_id"], item["service"]) == (
        "mem-1",
        INCIDENT,
        "catalog",
    )
    assert item["text"] == "failure: secret-ish text"
    [entry] = rows(
        database_url,
        "SELECT actor, details FROM audit_log WHERE action = 'memory.listed'",
    )
    assert entry["actor"] == "root" and entry["details"] == {"count": 1}


@pytest.mark.parametrize("role", ["viewer", "investigator", "approver"])
def test_only_admins_can_see_or_delete_memories(
    api: Callable[..., tuple[TestClient, FakeMemories]], role: str, database_url: str
) -> None:
    client, _ = api(role)
    assert client.get("/memories").status_code == 403
    assert client.delete(f"/memories/{INCIDENT}").status_code == 403
    client.headers.pop("Authorization")
    assert client.get("/memories").status_code == 401
    assert "memory.listed" not in actions(database_url)


def test_deleting_a_memory_is_audited(
    api: Callable[..., tuple[TestClient, FakeMemories]], database_url: str
) -> None:
    client, memories = api()
    memories.delete = lambda memory_id: MemoryItem(  # type: ignore[method-assign]
        memory_id, "the text", None, {"incident_id": INCIDENT}
    )
    response = client.delete(f"/memories/{INCIDENT}")
    assert response.status_code == 204
    [entry] = rows(
        database_url,
        "SELECT actor, details FROM audit_log WHERE action = 'memory.deleted'",
    )
    assert entry["actor"] == "root"
    assert entry["details"] == {"memory_id": INCIDENT, "incident": INCIDENT}
    assert "the text" not in str(entry)


def test_deleting_what_is_not_there_is_a_404_and_a_bad_id_is_refused(
    api: Callable[..., tuple[TestClient, FakeMemories]],
) -> None:
    client, _ = api()
    assert client.delete(f"/memories/{INCIDENT}").status_code == 404
    assert client.delete("/memories/not-an-id").status_code == 422


def test_memory_that_is_down_is_a_503_not_a_crash(
    make: Callable[..., TestClient], database_url: str
) -> None:
    def down() -> FakeMemories:
        raise MemoryUnavailable("OperationalError")

    client = make(Agent(), memories=down)
    client.headers.update(add_user(database_url, "root", "admin"))
    assert client.get("/memories").status_code == 503
    assert client.delete(f"/memories/{INCIDENT}").status_code == 503


def test_what_was_recalled_is_part_of_the_incident(
    make: Callable[..., TestClient],
) -> None:
    from helpers.backend_support import create, record

    past = [
        {
            "memory_id": "m1",
            "score": 0.4,
            "incident_id": INCIDENT,
            "runbook_id": "RB-003",
            "service": "catalog",
            "text": "failure: x",
        }
    ]
    with make(Agent(record(signature="F401", past_incidents=past))) as client:
        incident = create(client)
        [proposal] = client.get(f"/incidents/{incident}").json()["proposals"]
    assert proposal["past_incidents"] == past
