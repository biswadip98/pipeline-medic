"""The two modes, with a fake embedder and fake commands (no network, no model)."""

import json
from pathlib import Path

import pytest
from agent.budget import CallLedger
from agent.providers import MockProvider, ProviderError
from evals.fixcheck import run_command
from evals.replay import load_recording
from helpers.agent_flow import WordEmbedder

from evals import suite
from evals.cases import CASES, RECORDINGS, load_case

PASSING = "py-lint"


def runner(command: list[str], folder: Path) -> tuple[bool, str]:
    # Real git (the diff must really apply); every other command "passes"
    return run_command(command, folder) if command[0] == "git" else (True, "")


def cases(*names: str):
    return [load_case(CASES / n) for n in names]


def test_offline_replays_the_saved_answer_and_judges_the_fix() -> None:
    [flaky, lint] = suite.offline(cases("flaky-test", PASSING), WordEmbedder(), runner)
    # The flaky log is escalated by the agent itself: no model is asked
    assert flaky.run.outcome == "escalated" and flaky.model == "" and flaky.fix is None
    assert lint.run.outcome == "proposed" and lint.fix and lint.fix.passed
    assert not lint.stale, "the saved prompt hash no longer matches the prompt"


def test_offline_never_calls_a_model(monkeypatch) -> None:
    def refuse(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr("httpx.Client", refuse)
    suite.offline(cases(PASSING), WordEmbedder(), runner)


def test_a_missing_recording_is_an_escalation_not_a_crash(tmp_path: Path) -> None:
    [only] = suite.offline(cases(PASSING), WordEmbedder(), runner, tmp_path)
    assert only.run.outcome == "escalated" and not only.escalation_ok


def test_a_changed_prompt_is_reported_stale(tmp_path: Path) -> None:
    recording = json.loads((RECORDINGS / f"{PASSING}.json").read_text())
    recording["prompt_sha256"] = "0" * 64
    (tmp_path / f"{PASSING}.json").write_text(json.dumps(recording))
    [only] = suite.offline(cases(PASSING), WordEmbedder(), runner, tmp_path)
    assert only.stale and only.run.outcome == "proposed"


class Scripted:
    model = "scripted-model"

    def __init__(self, replies: list[str | Exception]) -> None:
        self.replies = replies

    def complete(self, messages: list[dict[str, str]]) -> str:
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def saved_reply() -> str:
    return load_recording(PASSING).replies[0]  # type: ignore[union-attr]


def ledger(tmp_path: Path) -> CallLedger:
    return CallLedger(tmp_path / "calls.jsonl")


def test_live_records_the_answers_and_counts_each_call(tmp_path: Path) -> None:
    calls = ledger(tmp_path)
    [only] = suite.live(
        cases(PASSING),
        WordEmbedder(),
        "run1",
        calls,
        runner,
        tmp_path / "rec",
        Scripted([saved_reply()]),
    )
    assert only.model == "scripted-model" and only.run.outcome == "proposed"
    assert load_recording(PASSING, tmp_path / "rec").replies == (saved_reply(),)  # type: ignore[union-attr]
    [entry] = [
        json.loads(x) for x in (tmp_path / "calls.jsonl").read_text().splitlines()
    ]
    assert entry["incident"].startswith("eval:run1:")


def test_a_failed_live_call_is_flagged_and_keeps_the_old_recording(
    tmp_path: Path,
) -> None:
    error = ProviderError("rate limit")
    [only] = suite.live(
        cases(PASSING),
        WordEmbedder(),
        "run2",
        ledger(tmp_path),
        runner,
        tmp_path / "rec",
        Scripted([error, error]),
    )
    assert only.errored
    assert not (tmp_path / "rec").exists()


def test_live_stops_at_the_call_cap(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("agent.budget.MAX_CALLS_PER_DAY", 0)
    [only] = suite.live(
        cases(PASSING),
        WordEmbedder(),
        "run3",
        ledger(tmp_path),
        runner,
        tmp_path / "rec",
        Scripted([saved_reply()]),
    )
    assert "limit" in only.run.reason and only.run.outcome == "escalated"


def test_live_refuses_the_mock_provider(tmp_path: Path) -> None:
    with pytest.raises(ProviderError, match="mock"):
        suite.live(
            cases(PASSING),
            WordEmbedder(),
            "r",
            ledger(tmp_path),
            provider=MockProvider(),
        )


def test_live_only_runs_the_named_cases(tmp_path: Path) -> None:
    slept: list[float] = []
    results = suite.live(
        cases("flaky-test", PASSING),
        WordEmbedder(),
        "run4",
        ledger(tmp_path),
        runner,
        tmp_path / "rec",
        Scripted([saved_reply()]),
        only={PASSING},
        pause=7,
        sleep=slept.append,
    )
    assert [r.case.name for r in results] == [PASSING] and slept == [7]


def test_every_case_that_needs_a_model_has_a_recording() -> None:
    needed = [c for c in cases(*sorted(p.name for p in CASES.iterdir())) if c.runbook]
    missing = [c.name for c in needed if load_recording(c.name) is None]
    assert not missing
