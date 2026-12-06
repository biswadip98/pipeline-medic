from dataclasses import dataclass, field
from typing import Any, Protocol


class MemoryUnavailable(Exception):
    """Memory cannot be used right now. Only a short code, never a message from a library."""


@dataclass(frozen=True)
class MemoryItem:
    id: str
    text: str
    score: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None


class Memories(Protocol):
    """What the rest of the code needs. The real one is `Mem0Memories`."""

    def add(self, text: str, metadata: dict[str, Any]) -> str:
        """Keep this text as it is (no model rewrites it). Returns the memory id."""
        ...

    def search(self, query: str, top_k: int) -> list[MemoryItem]: ...

    def list(self, limit: int) -> list[MemoryItem]: ...

    def find_incident(self, incident_id: str) -> MemoryItem | None: ...

    def delete(self, memory_id: str) -> MemoryItem | None:
        """Remove one memory. Returns what was removed, or None if there was none."""
        ...
