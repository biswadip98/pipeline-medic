"""A cap on model calls, kept in code so that no prompt or setting can lift it (D29).

Every call is written to a ledger *before* it is sent, so a call that fails, or
that the service rejects for rate limits, still counts. If the ledger cannot be
read or written, no call is made.
"""

import fcntl
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from mcp_server.access import PROJECT_ROOT

from agent.providers import Message, Provider, ProviderError, Usage

MAX_CALLS_PER_INCIDENT = 3
MAX_CALLS_PER_DAY = 50
DEFAULT_PATH = PROJECT_ROOT / "logs" / "model-calls.jsonl"


class BudgetExceeded(ProviderError):
    """No more model calls are allowed. A retry cannot help."""


class CallLedger:
    def __init__(
        self,
        path: Path = DEFAULT_PATH,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.path = path
        self.now = now

    def reserve(self, incident: str) -> None:
        """Count one call, or raise BudgetExceeded. Safe for parallel processes."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = os.open(self.path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(handle, "a+", encoding="utf-8") as file:
                # One at a time, so that two runs cannot both take the last call
                fcntl.flock(file, fcntl.LOCK_EX)
                file.seek(0)
                today, mine = self._counts(file.read(), incident)
                self._check(today, mine)
                entry = {"time": self.now().isoformat(), "incident": incident}
                file.write(json.dumps(entry) + "\n")
        except OSError:
            raise BudgetExceeded("model call log cannot be used") from None

    @staticmethod
    def _check(today: int, mine: int) -> None:
        if mine >= MAX_CALLS_PER_INCIDENT:
            raise BudgetExceeded(
                f"model call limit reached for this incident ({MAX_CALLS_PER_INCIDENT})"
            )
        if today >= MAX_CALLS_PER_DAY:
            raise BudgetExceeded(
                f"daily model call limit reached ({MAX_CALLS_PER_DAY})"
            )

    def _counts(self, text: str, incident: str) -> tuple[int, int]:
        today = self.now().date().isoformat()
        day = mine = 0
        for line in text.splitlines():
            try:
                entry = json.loads(line)
                when, name = str(entry["time"]), str(entry["incident"])
            except (ValueError, KeyError, TypeError):
                # Guessing could allow extra calls, so stop until it is fixed
                raise BudgetExceeded("model call log is unreadable") from None
            # Times are written in UTC, so the date is the first 10 characters
            if when[:10] == today:
                day += 1
            if name == incident:
                mine += 1
        return day, mine

    def wrap(self, provider: Provider, incident: str) -> Provider:
        return _Counted(provider, self, incident)


class _Counted:
    def __init__(self, provider: Provider, ledger: CallLedger, incident: str) -> None:
        self._provider = provider
        self._ledger = ledger
        self._incident = incident

    # What the tracing code reads; it does not matter that a call is counted
    @property
    def model(self) -> str:
        return str(getattr(self._provider, "model", type(self._provider).__name__))

    @property
    def label(self) -> str:
        return str(getattr(self._provider, "label", "unknown"))

    @property
    def last_usage(self) -> Usage | None:
        return getattr(self._provider, "last_usage", None)

    def complete(self, messages: list[Message]) -> str:
        self._ledger.reserve(self._incident)
        return self._provider.complete(messages)
