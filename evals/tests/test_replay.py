import json
from pathlib import Path

import pytest
from agent.providers import ProviderError
from evals.replay import (
    Recorder,
    Recording,
    Replay,
    load_recording,
    prompt_hash,
    save_recording,
)

MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


def recording(*replies: str, sha: str | None = None) -> Recording:
    return Recording("m", "now", sha or prompt_hash(MESSAGES), replies)


def test_replay_gives_the_replies_in_order_and_runs_out() -> None:
    replay = Replay(recording("a", "b"))
    assert [replay.complete(MESSAGES), replay.complete(MESSAGES)] == ["a", "b"]
    with pytest.raises(ProviderError, match="no more replies"):
        replay.complete(MESSAGES)


def test_replay_without_a_recording_says_how_to_make_one() -> None:
    with pytest.raises(ProviderError, match="make eval-live"):
        Replay(None).complete(MESSAGES)


def test_a_changed_prompt_marks_the_recording_stale() -> None:
    fresh = Replay(recording("a"))
    fresh.complete(MESSAGES)
    assert not fresh.stale
    stale = Replay(recording("a", sha="0" * 64))
    stale.complete(MESSAGES)
    assert stale.stale


def test_a_retry_does_not_change_the_prompt_that_is_compared() -> None:
    replay = Replay(recording("bad", "good"))
    replay.complete(MESSAGES)
    replay.complete([*MESSAGES, {"role": "assistant", "content": "bad"}])
    assert not replay.stale


class Inner:
    def __init__(self, *replies: str | Exception) -> None:
        self.replies = list(replies)

    def complete(self, messages: list[dict[str, str]]) -> str:
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_the_recorder_keeps_replies_and_the_first_prompt() -> None:
    recorder = Recorder(Inner("x", "y"), "model-1")
    recorder.complete(MESSAGES)
    recorder.complete([*MESSAGES, {"role": "user", "content": "again"}])
    saved = recorder.recording()
    assert saved and saved.replies == ("x", "y") and saved.model == "model-1"
    assert saved.prompt_sha256 == prompt_hash(MESSAGES)


def test_a_failed_call_means_nothing_is_saved() -> None:
    recorder = Recorder(Inner(ProviderError("rate limit"), "x"), "m")
    with pytest.raises(ProviderError):
        recorder.complete(MESSAGES)
    recorder.complete(MESSAGES)
    assert recorder.recording() is None


def test_a_recording_survives_a_round_trip(tmp_path: Path) -> None:
    save_recording("case", recording("a", "b"), tmp_path)
    assert load_recording("case", tmp_path) == recording("a", "b")
    assert load_recording("other", tmp_path) is None
    assert json.loads((tmp_path / "case.json").read_text())["replies"] == ["a", "b"]
