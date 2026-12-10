"""What each model call used, and what it cost (D54)."""

from agent.budget import BudgetExceeded, CallLedger
from agent.propose import ask
from agent.providers import Message, MockProvider, ProviderError, Usage
from agent.usage import cost_usd, load_prices, price_of
from helpers.agent_flow import Scripted, saved

from agent import usage

TABLE = {
    "models": {"vendor/paid": {"input": 3.0, "output": 15.0}},
    "providers": {"groq": {"input": 0, "output": 0}},
    "suffixes": {":free": {"input": 0, "output": 0}},
}


def test_a_paid_model_costs_its_price_per_million_tokens() -> None:
    # 2,000 in at $3 and 500 out at $15 per million
    assert cost_usd("OpenRouter", "vendor/paid", 2000, 500, TABLE) == 0.0135


def test_the_exact_model_beats_the_providers_plan() -> None:
    table = TABLE | {"models": {"big": {"input": 1.0, "output": 2.0}}}
    assert price_of("Groq", "big", table) == {"input": 1.0, "output": 2.0}
    assert price_of("Groq", "other", table) == {"input": 0.0, "output": 0.0}


def test_free_means_zero_and_unknown_means_no_price() -> None:
    assert cost_usd("Groq", "any-model", 100, 50, TABLE) == 0.0
    assert cost_usd("OpenRouter", "x/y:free", 100, 50, TABLE) == 0.0
    # No entry: not free, just not known
    assert cost_usd("OpenRouter", "x/y", 100, 50, TABLE) is None
    # A price but no token counts from the service: no cost either
    assert cost_usd("OpenRouter", "vendor/paid", None, None, TABLE) is None


def test_the_real_price_table_is_valid() -> None:
    table = load_prices()
    for group in ("models", "providers", "suffixes"):
        for rates in table[group].values():
            assert rates["input"] >= 0 and rates["output"] >= 0
    # The plan we really use is free
    assert cost_usd("Groq", "openai/gpt-oss-20b", 1000, 100) == 0.0


class Model(Scripted):
    model = "vendor/paid"
    label = "OpenRouter"
    last_usage = Usage(prompt=2000, completion=500)


def test_a_call_is_recorded_with_tokens_time_and_cost(monkeypatch) -> None:
    monkeypatch.setattr(usage, "load_prices", lambda: TABLE)
    with usage.collecting() as calls:
        ask(Model(), "evidence")
    [call] = calls
    assert (call.provider, call.model, call.attempt, call.ok) == (
        "OpenRouter",
        "vendor/paid",
        1,
        True,
    )
    assert (call.prompt_tokens, call.completion_tokens) == (2000, 500)
    assert call.cost_usd == 0.0135 and call.latency_ms >= 0


def test_a_failed_call_still_counts_and_a_retry_is_a_second_call() -> None:
    class Flaky(Model):
        def complete(self, messages: list[Message]) -> str:
            self.asked.append(messages)
            if len(self.asked) == 1:
                raise ProviderError("HTTP 500")
            return self.reply

    with usage.collecting() as calls:
        ask(Flaky(), "evidence")
    assert [(c.attempt, c.ok) for c in calls] == [(1, False), (2, True)]


def test_a_call_refused_by_the_cap_is_not_a_call(tmp_path) -> None:
    class Full(CallLedger):
        def reserve(self, incident: str) -> None:
            raise BudgetExceeded("limit")

    with usage.collecting() as calls:
        ask(Full(tmp_path / "x").wrap(Model(), "i"), "evidence")
    assert calls == []


def test_the_mock_provider_is_not_recorded() -> None:
    with usage.collecting() as calls:
        ask(MockProvider(), "evidence")
    assert calls == []


def test_outside_a_run_nothing_is_kept() -> None:
    ask(Model(), "evidence")
    assert usage.snapshot() == []


def test_the_saved_record_has_the_calls(run) -> None:
    state = run(model=Model())
    [call] = saved(state)["model_calls"]
    assert call["model"] == "vendor/paid" and call["prompt_tokens"] == 2000
    assert state["record"]["model_calls"] == [call]


def test_a_run_without_a_model_call_has_an_empty_list(run) -> None:
    assert saved(run("flaky-test"))["model_calls"] == []


def test_a_broken_price_file_never_stops_a_diagnosis(monkeypatch) -> None:
    def broken() -> dict:
        raise ValueError("bad file")

    monkeypatch.setattr(usage, "load_prices", broken)
    with usage.collecting() as calls:
        ask(Model(), "evidence")
    assert calls[0].cost_usd is None
