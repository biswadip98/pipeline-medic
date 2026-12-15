"""The runbook index, made when the image is built, so the cloud needs no database.

`python -m agent.runtime.index` reads runbooks/, embeds every chunk and writes one JSON
file. At start-up the file is loaded into the same in-memory store the tests use, so
search works exactly as it does against Postgres.
"""

import json
import os
from pathlib import Path

from mcp_server.access import PROJECT_ROOT, Allowlist

from agent.rag.chunks import Chunk, load_chunks
from agent.rag.embed import DIMENSIONS, MODEL, Embedder
from agent.rag.store import MemoryStore

DEFAULT_PATH = PROJECT_ROOT / "index" / "runbooks.json"


def index_path() -> Path:
    return Path(os.environ.get("RUNBOOK_INDEX") or DEFAULT_PATH)


def build(allowlist: Allowlist, embedder: Embedder, path: Path) -> int:
    chunks = load_chunks(allowlist)
    if not chunks:
        raise ValueError("no runbooks found")
    vectors = embedder.embed([c.text for c in chunks])
    rows = [
        {"runbook_id": c.runbook_id, "section": c.section, "text": c.text, "vector": v}
        for c, v in zip(chunks, vectors, strict=True)
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"model": MODEL, "rows": rows}), encoding="utf-8")
    return len(rows)


def load(path: Path) -> MemoryStore:
    data = json.loads(path.read_text(encoding="utf-8"))
    # Vectors made by another model would be compared with the wrong meaning
    if data.get("model") != MODEL:
        raise ValueError("the runbook index was made with another model")
    store = MemoryStore()
    rows = data["rows"]
    if any(len(r["vector"]) != DIMENSIONS for r in rows):
        raise ValueError("the runbook index has vectors of the wrong size")
    store.replace(
        [Chunk(r["runbook_id"], r["section"], r["text"]) for r in rows],
        [r["vector"] for r in rows],
    )
    return store


def main() -> None:
    from agent.rag.embed import LocalEmbedder

    count = build(Allowlist.from_env(), LocalEmbedder(), index_path())
    print(f"Indexed {count} chunks into {index_path()}")


if __name__ == "__main__":
    main()
