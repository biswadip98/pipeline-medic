"""What each model call used: tokens, time and money, for the metrics (D54).

The agent collects it while it runs; the backend stores it with the proposal. A
trace has the same numbers (D51), but a trace may be switched off or deleted, and
a cost figure must not depend on that.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

PRICES_FILE = Path(__file__).with_name("model_prices.json")
MILLION = 1_000_000


@dataclass(frozen=True)
class ModelCall:
    provider: str
    model: str
    attempt: int
    ok: bool
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None
    # None when no price is known: "unpriced" is not the same as free
    cost_usd: float | None


_calls: ContextVar[list[ModelCall] | None] = ContextVar("model_calls", default=None)


@contextmanager
def collecting() -> Iterator[list[ModelCall]]:
    """Every call made inside the block is added to the list."""
    calls: list[ModelCall] = []
    token = _calls.set(calls)
    try:
        yield calls
    finally:
        _calls.reset(token)


def record(call: ModelCall) -> None:
    """Outside `collecting` this does nothing, so tests and the evals need no setup."""
    calls = _calls.get()
    if calls is not None:
        calls.append(call)


def snapshot() -> list[ModelCall]:
    return list(_calls.get() or [])


def as_records(calls: list[ModelCall]) -> list[dict[str, Any]]:
    return [asdict(call) for call in calls]


# ---- the price table (a file, so a price change is a reviewed diff)


def load_prices(path: Path = PRICES_FILE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def price_of(
    provider: str, model: str, table: dict[str, Any] | None = None
) -> dict[str, float] | None:
    """US dollars per million tokens, as {"input": x, "output": y}, or None.

    The most specific entry wins: the exact model, then the provider's plan, then
    a model name suffix such as ":free". No entry means unknown, never free.
    """
    table = load_prices() if table is None else table
    models: dict[str, Any] = table.get("models", {})
    if model in models:
        return _rates(models[model])
    providers: dict[str, Any] = table.get("providers", {})
    if provider.lower() in providers:
        return _rates(providers[provider.lower()])
    for suffix, rates in table.get("suffixes", {}).items():
        if model.endswith(suffix):
            return _rates(rates)
    return None


def _rates(entry: dict[str, Any]) -> dict[str, float]:
    return {"input": float(entry["input"]), "output": float(entry["output"])}


def cost_usd(
    provider: str,
    model: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    table: dict[str, Any] | None = None,
) -> float | None:
    """The estimated cost of one call. None if the price or the token counts are unknown."""
    rates = price_of(provider, model, table)
    if rates is None or prompt_tokens is None or completion_tokens is None:
        return None
    total = prompt_tokens * rates["input"] + completion_tokens * rates["output"]
    return round(total / MILLION, 6)
