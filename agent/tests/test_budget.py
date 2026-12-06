"""The cap on model calls (D29). No network: the provider is a fake."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from agent.budget import (
    MAX_CALLS_PER_DAY,
    MAX_CALLS_PER_INCIDENT,
    BudgetExceeded,
    CallLedger,
)
from agent.proposal import escalation
from agent.propose import ask, propose
from agent.providers import Message, ProviderError

GOOD = escalation("from the model").model_dump_json()
NOON = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


class Model:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls = 0
        self.error = error

    def complete(self, messages: list[Message]) -> str:
        self.calls += 1
        if self.error:
            raise self.error
        return GOOD


@pytest.fixture
def ledger(tmp_path: Path) -> CallLedger:
    return CallLedger(tmp_path / "calls.jsonl", now=lambda: NOON)


def test_three_calls_per_incident_then_no_more(ledger: CallLedger) -> None:
    model = Model()
    counted = ledger.wrap(model, "8@abc")
    for _ in range(MAX_CALLS_PER_INCIDENT):
        counted.complete([])
    with pytest.raises(BudgetExceeded, match="incident"):
        counted.complete([])
    assert model.calls == MAX_CALLS_PER_INCIDENT


def test_another_incident_has_its_own_three(ledger: CallLedger) -> None:
    model = Model()
    for _ in range(MAX_CALLS_PER_INCIDENT):
        ledger.wrap(model, "8@abc").complete([])
    # A new commit of the same PR is a new incident
    ledger.wrap(model, "8@def").complete([])
    ledger.wrap(model, "9@abc").complete([])
    assert model.calls == MAX_CALLS_PER_INCIDENT + 2


def test_fifty_calls_per_day_then_no_more(ledger: CallLedger) -> None:
    model = Model()
    for n in range(MAX_CALLS_PER_DAY):
        ledger.wrap(model, f"incident-{n}").complete([])
    with pytest.raises(BudgetExceeded, match="daily"):
        ledger.wrap(model, "one-more").complete([])
    assert model.calls == MAX_CALLS_PER_DAY


def test_yesterdays_calls_do_not_count_against_today(tmp_path: Path) -> None:
    path = tmp_path / "calls.jsonl"
    yesterday = CallLedger(path, now=lambda: NOON - timedelta(days=1))
    for n in range(MAX_CALLS_PER_DAY):
        yesterday.reserve(f"old-{n}")
    CallLedger(path, now=lambda: NOON).reserve("new")


def test_a_failed_call_still_counts(ledger: CallLedger) -> None:
    model = Model(ProviderError("rate limit"))
    for _ in range(MAX_CALLS_PER_INCIDENT):
        with pytest.raises(ProviderError, match="rate limit"):
            ledger.wrap(model, "8@abc").complete([])
    with pytest.raises(BudgetExceeded):
        ledger.wrap(model, "8@abc").complete([])


def test_the_call_is_written_before_it_is_sent(ledger: CallLedger) -> None:
    seen: list[str] = []

    class Spy(Model):
        def complete(self, messages: list[Message]) -> str:
            seen.append(ledger.path.read_text())
            return GOOD

    ledger.wrap(Spy(), "8@abc").complete([])
    assert json.loads(seen[0])["incident"] == "8@abc"


@pytest.mark.parametrize("junk", ["not json\n", "[]\n", "{}\n"])
def test_an_unreadable_ledger_stops_all_calls(ledger: CallLedger, junk: str) -> None:
    ledger.path.write_text(junk)
    model = Model()
    with pytest.raises(BudgetExceeded, match="unreadable"):
        ledger.wrap(model, "8@abc").complete([])
    assert model.calls == 0


def test_a_ledger_that_cannot_be_written_stops_all_calls(tmp_path: Path) -> None:
    model = Model()
    folder = CallLedger(tmp_path)  # a folder, so it cannot be opened as a file
    with pytest.raises(BudgetExceeded, match="cannot be used"):
        folder.wrap(model, "8@abc").complete([])
    assert model.calls == 0


def test_the_ledger_is_private_to_the_owner(ledger: CallLedger) -> None:
    ledger.reserve("8@abc")
    assert ledger.path.stat().st_mode & 0o077 == 0
    assert os.access(ledger.path, os.W_OK)


def test_a_refused_call_is_not_retried_and_escalates(ledger: CallLedger) -> None:
    model = Model()
    for _ in range(MAX_CALLS_PER_INCIDENT):
        ledger.reserve("8@abc")
    result = ask(ledger.wrap(model, "8@abc"), "log")
    assert result.escalate and "incident" in result.reason and model.calls == 0


def test_the_mock_provider_is_not_counted(ledger: CallLedger) -> None:
    for _ in range(MAX_CALLS_PER_INCIDENT + 1):
        result = propose("log", {"LLM_PROVIDER": "mock"}, incident="8@a", ledger=ledger)
        assert "mock provider" in result.reason
    assert not ledger.path.exists()
