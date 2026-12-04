"""Index the runbooks, and search them with a failed log.

score = (similarity + signature) / 2
  similarity: 0 to 1, how close in meaning the log is to the chunk
  signature:  1 if a typical log line of that runbook is in the log, else 0

Similarity alone cannot say "none of these": an error with no runbook can score
higher than a correct match.
"""

import re
from dataclasses import dataclass
from typing import Literal

from mcp_server.access import Allowlist

from agent.rag.chunks import Chunk, load_chunks
from agent.rag.embed import Embedder
from agent.rag.signatures import appears, signatures
from agent.rag.store import Store

NO_MATCH: Literal["NO_MATCH"] = "NO_MATCH"
# Above 0.5, a match needs a signature. Lower it to accept meaning alone
THRESHOLD = 0.55
TOP = 3
# The model reads about 256 tokens at once, so a log is compared in pieces
WINDOW_LINES = 8
MAX_LINES = 200


@dataclass(frozen=True)
class Match:
    runbook_id: str
    section: str
    text: str
    score: float
    similarity: float
    signature: bool


def index(allowlist: Allowlist, embedder: Embedder, store: Store) -> int:
    chunks = load_chunks(allowlist)
    if not chunks:
        raise ValueError("no runbooks found")
    store.replace(chunks, embedder.embed([c.text for c in chunks]))
    return len(chunks)


def _windows(log: str) -> list[str]:
    lines = [
        line
        for line in log.splitlines()
        if line.strip() and not re.match(r"=== job:|##\[(end)?group\]", line)
    ][-MAX_LINES:]
    return [
        "\n".join(lines[start : start + WINDOW_LINES])
        for start in range(0, len(lines), WINDOW_LINES)
    ]


def rank(log: str, embedder: Embedder, store: Store) -> list[Match]:
    """Every chunk, best first, with no threshold applied."""
    windows = _windows(log)
    if not windows:
        return []
    best: dict[Chunk, float] = {}
    for vector in embedder.embed(windows):
        for chunk, similarity in store.similarities(vector):
            best[chunk] = max(best.get(chunk, 0.0), min(similarity, 1.0))
    hits = {
        chunk.runbook_id
        for chunk in best
        if chunk.section == "Symptoms" and appears(signatures(chunk.text), log)
    }
    matches = [
        Match(
            chunk.runbook_id,
            chunk.section,
            chunk.text,
            score=(similarity + (chunk.runbook_id in hits)) / 2,
            similarity=similarity,
            signature=chunk.runbook_id in hits,
        )
        for chunk, similarity in best.items()
    ]
    return sorted(matches, key=lambda m: (-m.score, m.runbook_id, m.section))


def search(
    query: str, embedder: Embedder, store: Store, threshold: float = THRESHOLD
) -> list[Match] | Literal["NO_MATCH"]:
    """The best chunks, at most three, that reach the threshold."""
    matches = [m for m in rank(query, embedder, store) if m.score >= threshold]
    return matches[:TOP] or NO_MATCH
