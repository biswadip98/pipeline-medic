"""Unit tests: no model, no database, no network."""

import hashlib
from pathlib import Path

import pytest
from agent.rag.chunks import load_chunks, split_runbook
from agent.rag.search import NO_MATCH, index, rank, search
from agent.rag.signatures import appears, signatures
from agent.rag.store import MemoryStore
from chaos_logs import EXPECTED, load
from mcp_server.access import PROJECT_ROOT, AccessDenied, Allowlist


class WordEmbedder:
    """Counts words into 64 slots. Crude, but enough to test the plumbing."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * 64
            for word in text.lower().split():
                vector[hashlib.sha256(word.encode()).digest()[0] % 64] += 1
            length = sum(v * v for v in vector) ** 0.5 or 1.0
            vectors.append([v / length for v in vector])
        return vectors


@pytest.fixture
def allowlist(tmp_path: Path) -> Allowlist:
    """The real runbooks, with an empty folder standing in for shoplite."""
    return Allowlist(tmp_path)


@pytest.fixture
def store(allowlist: Allowlist) -> MemoryStore:
    store = MemoryStore()
    index(allowlist, WordEmbedder(), store)
    return store


def test_runbooks_are_split_into_sections(allowlist: Allowlist) -> None:
    chunks = load_chunks(allowlist)
    assert len(chunks) == 8 * 6
    assert {c.runbook_id for c in chunks} == {f"RB-00{n}" for n in range(1, 9)}
    first = split_runbook("RB-009", "# Title\n\n**ID:** RB-009\n\n## Symptoms\n- x\n")
    assert [(c.section, c.text) for c in first] == [
        ("Symptoms", "Title\nSymptoms\n- x")
    ]


def test_indexing_cannot_follow_a_link_out(tmp_path: Path) -> None:
    project, shoplite = tmp_path / "project", tmp_path / "shoplite"
    shoplite.mkdir()
    (project / "runbooks").mkdir(parents=True)
    (project / "docs").mkdir()
    (project / "docs" / "answers.md").write_text("# A\n## Symptoms\nx\n")
    (project / "runbooks" / "RB-001.md").symlink_to(project / "docs" / "answers.md")
    with pytest.raises(AccessDenied):
        load_chunks(Allowlist(shoplite, project))


def test_indexing_nothing_keeps_the_old_index(tmp_path: Path) -> None:
    project, shoplite = tmp_path / "project", tmp_path / "shoplite"
    shoplite.mkdir()
    (project / "runbooks").mkdir(parents=True)
    with pytest.raises(ValueError, match="no runbooks"):
        index(Allowlist(shoplite, project), WordEmbedder(), MemoryStore())


def test_signatures_come_from_symptom_lines_only() -> None:
    found = signatures(
        "- `error TS<n>: Type '<a>' is wrong`\n"
        "- The `npm run build` step fails\n"
        "- `<x>: y`\n"
    )
    assert len(found) == 1
    assert appears(found, 'src/a.ts(1,2): error TS2322: Type "b" is wrong')
    assert not appears(found, "npm run build")


@pytest.mark.parametrize(("name", "expected"), EXPECTED.items())
def test_signatures_pick_the_right_runbook(
    store: MemoryStore, name: str, expected: str
) -> None:
    """Which runbooks have a typical line in the log. No model involved."""
    hits = {
        m.runbook_id for m in rank(load(name), WordEmbedder(), store) if m.signature
    }
    if expected == NO_MATCH:
        assert hits == set()
    else:
        assert expected in hits


def test_search_returns_three_scored_chunks(store: MemoryStore) -> None:
    result = search(load("py-lint"), WordEmbedder(), store)
    assert result != NO_MATCH
    assert len(result) == 3 and result[0].runbook_id == "RB-003"
    assert all(0.55 <= m.score <= 1 for m in result)


@pytest.mark.parametrize(
    "query",
    [
        "",
        "OSError: [Errno 28] No space left on device",
        "The operation was canceled.",
    ],
)
def test_unknown_failures_do_not_match(store: MemoryStore, query: str) -> None:
    assert search(query, WordEmbedder(), store) == NO_MATCH


def test_the_threshold_decides(store: MemoryStore) -> None:
    assert search(load("py-lint"), WordEmbedder(), store, threshold=1.1) == NO_MATCH
    assert search("disk full", WordEmbedder(), store, threshold=0.0) != NO_MATCH


def test_every_runbook_has_signatures() -> None:
    for path in (PROJECT_ROOT / "runbooks").glob("RB-*.md"):
        symptoms = split_runbook(path.name[:6], path.read_text())[0]
        assert symptoms.section == "Symptoms" and signatures(symptoms.text), path.name
