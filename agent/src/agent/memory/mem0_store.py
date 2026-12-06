"""mem0 (the self-hosted library) on our own Postgres + pgvector (D41).

What this module makes sure of, because mem0's defaults are different:
  - no usage data leaves the machine: telemetry is switched off before the import;
  - no model is called: `add` is always `infer=False`, which stores our text as it is,
    and the model slot is filled with one that refuses to answer;
  - vectors come from the local embedding model, with no API key;
  - nothing is written outside the project: no `~/.mem0`, no history database.
"""

import logging
import os
import threading
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.conninfo import make_conninfo

from agent.memory.model import Memories, MemoryItem, MemoryUnavailable
from agent.rag.embed import CACHE_DIR, DIMENSIONS, MODEL
from agent.rag.store import DEFAULT_URL

# One scope and one table for all of PipelineMedic's memories
SCOPE = {"agent_id": "pipelinemedic"}
COLLECTION = "pm_memories"
CONNECT_TIMEOUT_SECONDS = 5
# Only the scoring threshold is ours: below it a hit is not a hit at all
SEARCH_FLOOR = 0.0


def _prepare_environment() -> None:
    """Before `import mem0`: it reads these when it is imported."""
    os.environ["MEM0_TELEMETRY"] = "False"  # forced: never a setting
    os.environ["MEM0_DIR"] = str(CACHE_DIR.parent / "mem0")
    os.environ.setdefault("FASTEMBED_CACHE_PATH", str(CACHE_DIR))
    # Its warnings about optional language tools it does not need
    logging.getLogger("mem0").setLevel(logging.ERROR)


class _NoModel:
    """mem0 insists on a language model object. This one can never be asked."""

    def generate_response(self, *args: object, **kwargs: object) -> str:
        raise MemoryUnavailable("model_not_allowed")


def _item(raw: Mapping[str, Any]) -> MemoryItem:
    metadata = raw.get("metadata")
    return MemoryItem(
        id=str(raw["id"]),
        text=str(raw.get("memory", "")),
        score=raw.get("score"),
        metadata=dict(metadata) if isinstance(metadata, dict) else {},
        created_at=raw.get("created_at"),
    )


class Mem0Memories:
    def __init__(self, database_url: str = DEFAULT_URL) -> None:
        _prepare_environment()
        try:
            # The vector extension is the one thing mem0 does not create itself
            with psycopg.connect(
                database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
            ) as connection:
                connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
            from mem0 import Memory

            self._memory = Memory.from_config(self._config(database_url))
            self._memory.llm = _NoModel()
        except Exception as error:  # noqa: BLE001 - the library's text could hold anything
            raise MemoryUnavailable(type(error).__name__) from None

    @staticmethod
    def _config(database_url: str) -> dict[str, Any]:
        return {
            "vector_store": {
                "provider": "pgvector",
                "config": {
                    "connection_string": make_conninfo(
                        database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
                    ),
                    "collection_name": COLLECTION,
                    "embedding_model_dims": DIMENSIONS,
                },
            },
            "embedder": {"provider": "fastembed", "config": {"model": MODEL}},
            # Never reached (see _NoModel), and pointed at nothing in case it were
            "llm": {
                "provider": "vllm",
                "config": {"vllm_base_url": "http://127.0.0.1:9/v1"},
            },
            # Our audit log is the history; no SQLite file is made
            "history_db_path": ":memory:",
        }

    def close(self) -> None:
        """Give the database connections back (tests, and a clean shutdown)."""
        for part in (
            self._memory.vector_store,
            getattr(self._memory, "_entity_store", None),
        ):
            pool = getattr(part, "connection_pool", None)
            if pool is not None:
                pool.close()

    def add(self, text: str, metadata: dict[str, Any]) -> str:
        try:
            done = self._memory.add(text, infer=False, metadata=metadata, **SCOPE)
            return str(done["results"][0]["id"])
        except Exception as error:  # noqa: BLE001
            raise MemoryUnavailable(type(error).__name__) from None

    def search(self, query: str, top_k: int) -> list[MemoryItem]:
        try:
            found = self._memory.search(
                query, filters=dict(SCOPE), top_k=top_k, threshold=SEARCH_FLOOR
            )
            return [_item(r) for r in found["results"]]
        except Exception as error:  # noqa: BLE001
            raise MemoryUnavailable(type(error).__name__) from None

    def list(self, limit: int) -> list[MemoryItem]:
        try:
            found = self._memory.get_all(filters=dict(SCOPE), top_k=limit)
            return [_item(r) for r in found["results"]]
        except Exception as error:  # noqa: BLE001
            raise MemoryUnavailable(type(error).__name__) from None

    def find_incident(self, incident_id: str) -> MemoryItem | None:
        try:
            found = self._memory.get_all(
                filters={**SCOPE, "incident_id": incident_id}, top_k=1
            )
            return _item(found["results"][0]) if found["results"] else None
        except Exception as error:  # noqa: BLE001
            raise MemoryUnavailable(type(error).__name__) from None

    def delete(self, memory_id: str) -> MemoryItem | None:
        try:
            before = self._memory.get(memory_id)
            if not before:
                return None
            self._memory.delete(memory_id)
            return _item(before)
        except Exception as error:  # noqa: BLE001
            raise MemoryUnavailable(type(error).__name__) from None


_lock = threading.Lock()
_shared: Mem0Memories | None = None


def real_memories(settings: Mapping[str, str | None] | None = None) -> Memories:
    """The one shared connection to memory. Raises MemoryUnavailable; a failure is
    not remembered, so the next call tries again."""
    global _shared
    with _lock:
        if _shared is None:
            if settings is None:
                from agent.propose import load_settings

                settings = load_settings()
            _shared = Mem0Memories(settings.get("DATABASE_URL") or DEFAULT_URL)
        return _shared
