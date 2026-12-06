"""What goes into memory and what comes back out: no model, no network."""

from typing import Any

import pytest
from agent.memory.model import MemoryItem
from agent.memory.recall import MIN_SCORE, TOP, recall
from agent.memory.text import failure_signature, fix_summary, memory_text, service_of

SECRET = "ghp_" + "Zx9" * 14
LOG = """=== job: catalog-ci
2026-12-05T05:36:07.1234567Z ##[group]Run ruff check
2026-12-05T05:36:08Z app/main.py:1:8: F401 `os` imported but unused
2026-12-05T05:36:08Z \x1b[31mFound 1 error.\x1b[0m
2026-12-05T05:36:09Z ##[endgroup]
2026-12-05T05:36:09Z ##[error]Process completed with exit code 1.
"""
DIFF = "--- a/services/catalog/app/main.py\n+++ b/services/catalog/app/main.py\n@@ -1,2 +1,1 @@\n-import os\n import sys\n"


def test_the_signature_keeps_the_telling_lines_without_times_or_colours() -> None:
    signature = failure_signature(LOG)
    assert signature.splitlines() == [
        "app/main.py:1:8: F401 `os` imported but unused",
        "Found 1 error.",
        "##[error]Process completed with exit code 1.",
    ]


def test_the_signature_is_short_redacted_and_never_empty_for_a_real_log() -> None:
    noisy = "\n".join(f"error number {n}" for n in range(40)) + f"\ntoken={SECRET}\n"
    signature = failure_signature(noisy)
    assert len(signature.splitlines()) <= 5 and SECRET not in signature
    # No line looks like an error: the last lines still say something
    assert failure_signature("step one\nstep two\n") == "step one\nstep two"
    assert failure_signature("") == ""
    assert max(map(len, failure_signature("error " + "x" * 1000).splitlines())) <= 200


def test_service_and_summary_come_from_the_files_and_the_diff() -> None:
    assert service_of(["README.md", "services/orders/app/x.py"]) == "orders"
    assert service_of(["README.md"]) == "unknown"
    assert fix_summary(DIFF) == "+0/-1 lines: `-import os`"
    assert "more" in fix_summary("\n".join(f"+line {n}" for n in range(9)))
    assert fix_summary("") == "no changed lines"


def test_the_memory_text_has_every_fact_and_no_secret() -> None:
    text = memory_text(
        incident_id="11111111-1111-4111-8111-111111111111",
        signature=f"F401 unused import\npassword={SECRET}",
        runbook_id="RB-003",
        files=["services/catalog/app/main.py"],
        diff=DIFF,
        approver="jetha",
    )
    for fact in (
        "service: catalog",
        "F401 unused import",
        "runbook: RB-003",
        "files changed: services/catalog/app/main.py",
        "fix: +0/-1 lines: `-import os`",
        "approved by: jetha",
        "incident: 11111111-1111-4111-8111-111111111111",
    ):
        assert fact in text
    assert SECRET not in text


class Found:
    def __init__(self, items: list[MemoryItem] | Exception) -> None:
        self.items, self.asked = items, []

    def search(self, query: str, top_k: int) -> list[MemoryItem]:
        self.asked.append((query, top_k))
        if isinstance(self.items, Exception):
            raise self.items
        return self.items


def item(n: int, score: float | None, **meta: Any) -> MemoryItem:
    return MemoryItem(f"m{n}", f"failure {n}", score, meta)


def test_recall_returns_the_top_two_above_the_floor() -> None:
    memory = Found(
        [
            item(1, 0.5, incident_id="i1", runbook_id="RB-003", service="catalog"),
            item(2, 0.4),
            item(3, 0.35),
            item(4, MIN_SCORE - 0.01),
        ]
    )
    got = recall(lambda: memory, "sig")
    assert memory.asked == [("sig", TOP)]
    assert [p.memory_id for p in got] == ["m1", "m2"] and TOP == 2
    assert (got[0].incident_id, got[0].runbook_id, got[0].service) == (
        "i1",
        "RB-003",
        "catalog",
    )


def test_weak_matches_are_dropped() -> None:
    assert recall(lambda: Found([item(1, 0.1), item(2, None)]), "sig") == []


@pytest.mark.parametrize("trouble", [RuntimeError("down"), TimeoutError()])
def test_memory_down_means_no_recall_not_an_error(trouble: Exception) -> None:
    assert recall(lambda: Found(trouble), "sig") == []

    def broken() -> Found:
        raise trouble

    assert recall(broken, "sig") == []


def test_an_empty_signature_asks_nothing() -> None:
    memory = Found([item(1, 0.9)])
    assert recall(lambda: memory, "  ") == [] and memory.asked == []


def test_recalled_text_is_redacted_and_cut() -> None:
    long = MemoryItem("m1", f"token {SECRET} " + "x" * 5000, 0.5, {})
    [got] = recall(lambda: Found([long]), "sig")
    assert SECRET not in got.text and len(got.text) <= 800
