"""Looking up past incidents while diagnosing. A hint for the model, never an answer."""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass

from mcp_server.redact import redact

from agent.memory.model import Memories, MemoryItem

TOP = 2
# Measured on mem0's score with the local model: the same failure scores about 0.35,
# a different one 0.1 to 0.3. Below this a "similar" incident would only mislead
MIN_SCORE = 0.25
TEXT_MAX = 800

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PastIncident:
    memory_id: str
    score: float
    incident_id: str | None
    runbook_id: str | None
    service: str | None
    text: str

    def record(self) -> dict[str, object]:
        return asdict(self)


def _past(item: MemoryItem) -> PastIncident:
    meta = item.metadata
    return PastIncident(
        memory_id=item.id,
        score=round(item.score or 0.0, 3),
        incident_id=_text(meta.get("incident_id")),
        runbook_id=_text(meta.get("runbook_id")),
        service=_text(meta.get("service")),
        # Stored redacted; redacted again on the way out
        text=redact(item.text)[:TEXT_MAX],
    )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def recall(
    memories: Callable[[], Memories], signature: str, top: int = TOP
) -> list[PastIncident]:
    """At most two past incidents. Any trouble with memory gives an empty list."""
    if not signature.strip():
        return []
    try:
        items = memories().search(signature, top)
    except Exception as error:  # noqa: BLE001 - diagnosis goes on without memory
        logger.warning("memory not used: %s", type(error).__name__)
        return []
    found = [i for i in items if (i.score or 0.0) >= MIN_SCORE]
    return [_past(i) for i in found[:top]]
