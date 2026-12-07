"""The real model and the real database: `make retrieval`.

Left out of `make test` because it needs Docker and, once, a model download.
"""

import pytest
from agent.propose import load_settings
from agent.rag.embed import LocalEmbedder
from agent.rag.search import NO_MATCH, THRESHOLD, index, rank, search
from agent.rag.store import DEFAULT_URL, PgStore
from helpers.chaos_logs import EXPECTED, load
from mcp_server.access import Allowlist

pytestmark = pytest.mark.retrieval


@pytest.fixture(scope="module")
def retrieval(tmp_path_factory: pytest.TempPathFactory) -> tuple:
    url = load_settings().get("DATABASE_URL") or DEFAULT_URL
    # Its own table, so that running the test leaves your index alone
    store = PgStore(url, table="runbook_chunks_test")
    embedder = LocalEmbedder()
    index(Allowlist(tmp_path_factory.mktemp("shoplite")), embedder, store)
    return embedder, store


def test_print_the_scores(retrieval: tuple) -> None:
    print(f"\nthreshold {THRESHOLD}. best chunk per runbook: score(similarity)")
    for name, expected in EXPECTED.items():
        best: dict = {}
        for match in rank(load(name), *retrieval):
            best.setdefault(match.runbook_id, match)
        top = list(best.values())[:3]
        scores = "  ".join(
            f"{m.runbook_id} {m.score:.3f}({m.similarity:.3f})" for m in top
        )
        print(f"{name:<20} want {expected:<8} | {scores}")


@pytest.mark.parametrize(("name", "expected"), EXPECTED.items())
def test_the_right_runbook_comes_first(
    retrieval: tuple, name: str, expected: str
) -> None:
    result = search(load(name), *retrieval)
    if expected == NO_MATCH:
        assert result == NO_MATCH
    else:
        assert result != NO_MATCH and result[0].runbook_id == expected
