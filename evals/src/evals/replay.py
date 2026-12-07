"""The model, recorded. Offline runs replay the answers that live runs saved.

A recording holds the raw replies, in order (a first reply that fails the schema
is followed by the retry), and a hash of the prompt they answered. If the prompt
changes later, the recording still replays, but the scorecard marks it stale: it
no longer tests the current prompt, and only a live run can fix that.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from agent.providers import Message, Provider, ProviderError

from evals.cases import RECORDINGS


def prompt_hash(messages: list[Message]) -> str:
    text = json.dumps(messages, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Recording:
    model: str
    recorded_at: str
    prompt_sha256: str
    replies: tuple[str, ...]


def load_recording(name: str, folder: Path = RECORDINGS) -> Recording | None:
    path = folder / f"{name}.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return Recording(
        data["model"],
        data["recorded_at"],
        data["prompt_sha256"],
        tuple(data["replies"]),
    )


def save_recording(name: str, recording: Recording, folder: Path = RECORDINGS) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = {
        "model": recording.model,
        "recorded_at": recording.recorded_at,
        "prompt_sha256": recording.prompt_sha256,
        "replies": list(recording.replies),
    }
    (folder / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")


@dataclass
class Replay:
    """Gives the recorded replies back, in order. Never touches the network."""

    recording: Recording | None
    asked: int = 0
    stale: bool = False
    seen_prompt: str | None = field(default=None)

    def complete(self, messages: list[Message]) -> str:
        if self.recording is None:
            raise ProviderError("no recording for this case: run `make eval-live`")
        if self.seen_prompt is None:
            # The first call only: a retry adds the model's own reply to the messages
            self.seen_prompt = prompt_hash(messages)
            self.stale = self.seen_prompt != self.recording.prompt_sha256
        if self.asked >= len(self.recording.replies):
            raise ProviderError("the recording has no more replies")
        reply = self.recording.replies[self.asked]
        self.asked += 1
        return reply


@dataclass
class Recorder:
    """Passes calls to a real provider and keeps what came back."""

    inner: Provider
    model: str
    replies: list[str] = field(default_factory=list)
    first_prompt: str | None = None
    failed: bool = False

    def complete(self, messages: list[Message]) -> str:
        if self.first_prompt is None:
            self.first_prompt = prompt_hash(messages)
        try:
            reply = self.inner.complete(messages)
        except ProviderError:
            # A half recording would replay a different story than the one that ran
            self.failed = True
            raise
        self.replies.append(reply)
        return reply

    def recording(self) -> Recording | None:
        if self.failed or not self.replies or self.first_prompt is None:
            return None
        now = datetime.now(UTC).isoformat(timespec="seconds")
        return Recording(self.model, now, self.first_prompt, tuple(self.replies))
