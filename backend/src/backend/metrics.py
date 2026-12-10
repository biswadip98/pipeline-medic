"""Numbers about how PipelineMedic is doing (D54): one source, two shapes.

`summary()` is for the dashboard's Ops page; `Collector` gives the same numbers to
Prometheus. Both read the database when asked, so they survive a restart and there
is no second place that can disagree. Nothing here holds a secret or any text from a
log: only counts, times, model names and statuses.

Definitions (also shown on the Ops page):
- MTTR: from the incident being reported to its CI being green after the merge.
- Waiting for approval: from the proposal being stored to a person's decision.
- Approval to resolved: from an approval to the resolved state.
- Fix rate: resolved incidents / incidents that are over (not still in progress).
- Escalation rate: escalated incidents / incidents the agent has finished with.
- Model calls today: UTC day, like the call cap (the cap itself is kept in a file
  by agent.budget, so this count from the database can differ slightly).
"""

import statistics
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Any

import psycopg
from agent.budget import MAX_CALLS_PER_DAY, MAX_CALLS_PER_INCIDENT
from prometheus_client.core import (
    CounterMetricFamily,
    GaugeMetricFamily,
    HistogramMetricFamily,
    Metric,
)
from prometheus_client.registry import Collector as PrometheusCollector

from backend.db import STATUSES, connect

# Statuses where nothing more will happen without a person starting it again
OVER = (
    "escalated",
    "rejected",
    "failed",
    "declined",
    "resolved",
    "failed_after_merge",
)
# The agent has not finished, or it never produced an answer
NOT_DIAGNOSED = ("running", "failed")
DAYS = 14

# Seconds. People are slow compared to the agent, so the scale runs to days
DURATION_BUCKETS = (30, 60, 120, 300, 600, 1800, 3600, 7200, 21600, 86400, 259200)
LATENCY_BUCKETS = (0.5, 1, 2, 5, 10, 20, 30, 60)

_RESOLVED = (
    "SELECT incident_id, min(time) AS at FROM audit_log"
    " WHERE action = 'execution.resolved' AND incident_id IS NOT NULL"
    " GROUP BY incident_id"
)
_QUERIES = {
    "mttr": (
        f"WITH resolved AS ({_RESOLVED})"
        " SELECT EXTRACT(EPOCH FROM r.at - i.created_at)::float8 AS seconds"
        " FROM incidents i JOIN resolved r ON r.incident_id = i.id"
        " WHERE i.status = 'resolved'"
    ),
    "approval_wait": (
        "SELECT EXTRACT(EPOCH FROM a.created_at - p.created_at)::float8 AS seconds"
        " FROM approvals a JOIN proposals p ON p.id = a.proposal_id"
    ),
    "approval_to_resolved": (
        f"WITH resolved AS ({_RESOLVED})"
        " SELECT EXTRACT(EPOCH FROM r.at - a.created_at)::float8 AS seconds"
        " FROM approvals a JOIN resolved r ON r.incident_id = a.incident_id"
        " JOIN incidents i ON i.id = a.incident_id"
        " WHERE a.decision = 'approved' AND i.status = 'resolved'"
    ),
}


def _seconds(connection: psycopg.Connection, name: str) -> list[float]:
    rows = connection.execute(_QUERIES[name]).fetchall()  # type: ignore[arg-type]
    # A clock step could make one negative; a duration below zero is not a duration
    return [max(0.0, float(r["seconds"])) for r in rows]


def _stat(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "mean": None, "median": None, "p90": None}
    ordered = sorted(values)
    p90 = ordered[min(len(ordered) - 1, int(0.9 * len(ordered)))]
    return {
        "count": len(ordered),
        "mean": round(statistics.fmean(ordered), 1),
        "median": round(statistics.median(ordered), 1),
        "p90": round(p90, 1),
    }


def _by_status(connection: psycopg.Connection) -> dict[str, int]:
    rows = connection.execute(
        "SELECT status, count(*) AS n FROM incidents GROUP BY status"
    ).fetchall()
    found = {r["status"]: int(r["n"]) for r in rows}
    return {status: found.get(status, 0) for status in STATUSES}


def _ratio(top: int, bottom: int) -> float | None:
    return round(top / bottom, 4) if bottom else None


def _rates(by_status: dict[str, int]) -> dict[str, Any]:
    total = sum(by_status.values())
    over = sum(by_status[s] for s in OVER)
    diagnosed = total - sum(by_status[s] for s in NOT_DIAGNOSED)
    return {
        "resolved": by_status["resolved"],
        "over": over,
        "fix_rate": _ratio(by_status["resolved"], over),
        "escalated": by_status["escalated"],
        "diagnosed": diagnosed,
        "escalation_rate": _ratio(by_status["escalated"], diagnosed),
    }


def _today(connection: psycopg.Connection) -> int:
    row = connection.execute(
        "SELECT count(*) AS n FROM model_calls"
        " WHERE (created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date"
    ).fetchone()
    return int(row["n"]) if row else 0


def _tokens_per_day(connection: psycopg.Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT d::date AS day,"
        " coalesce(sum(m.prompt_tokens), 0)::bigint AS prompt,"
        " coalesce(sum(m.completion_tokens), 0)::bigint AS completion,"
        " count(m.id) AS calls"
        " FROM generate_series((now() AT TIME ZONE 'UTC')::date - %s,"
        "   (now() AT TIME ZONE 'UTC')::date, interval '1 day') AS d"
        " LEFT JOIN model_calls m"
        "   ON (m.created_at AT TIME ZONE 'UTC')::date = d::date"
        " GROUP BY d ORDER BY d",
        (DAYS - 1,),
    ).fetchall()
    return [
        {
            "date": r["day"].isoformat(),
            "prompt_tokens": int(r["prompt"]),
            "completion_tokens": int(r["completion"]),
            "calls": int(r["calls"]),
        }
        for r in rows
    ]


def _model_totals(connection: psycopg.Connection) -> dict[str, Any]:
    row = connection.execute(
        "SELECT count(*) AS calls,"
        " coalesce(sum(prompt_tokens), 0)::bigint AS prompt,"
        " coalesce(sum(completion_tokens), 0)::bigint AS completion,"
        " sum(cost_usd)::float8 AS cost,"
        " count(*) FILTER (WHERE cost_usd IS NULL) AS unpriced"
        " FROM model_calls"
    ).fetchone()
    assert row is not None
    return {
        "calls": int(row["calls"]),
        "prompt_tokens": int(row["prompt"]),
        "completion_tokens": int(row["completion"]),
        "cost_usd": row["cost"],
        "unpriced_calls": int(row["unpriced"]),
    }


def summary(url: str) -> dict[str, Any]:
    """Everything the Ops page shows."""
    with connect(url) as connection:
        # One snapshot, so the numbers on the page agree with each other
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        by_status = _by_status(connection)
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "incidents": {"total": sum(by_status.values()), "by_status": by_status},
            "durations_seconds": {
                name: _stat(_seconds(connection, name)) for name in _QUERIES
            },
            "rates": _rates(by_status),
            "model": {
                "calls_today": _today(connection),
                "daily_cap": MAX_CALLS_PER_DAY,
                "per_incident_cap": MAX_CALLS_PER_INCIDENT,
                "totals": _model_totals(connection),
                "tokens_per_day": _tokens_per_day(connection),
            },
        }


# ---- Prometheus

PREFIX = "pipelinemedic_"


def _histogram(
    name: str,
    help_text: str,
    values: Sequence[float],
    bounds: Sequence[float],
    labels: Sequence[str] = (),
    label_values: Sequence[str] = (),
) -> HistogramMetricFamily:
    family = HistogramMetricFamily(PREFIX + name, help_text, labels=list(labels))
    family.add_metric(list(label_values), *_buckets(values, bounds))
    return family


def _buckets(
    values: Sequence[float], bounds: Sequence[float]
) -> tuple[list[tuple[str, int]], float]:
    cumulative = [(str(float(b)), sum(1 for v in values if v <= b)) for b in bounds]
    return [*cumulative, ("+Inf", len(values))], float(sum(values))


class Collector(PrometheusCollector):
    """Reads the database at each scrape. Counters are sums over all rows, which
    only grow, so Prometheus's rate() and increase() work on them."""

    def __init__(self, url: str) -> None:
        self.url = url

    def collect(self) -> Iterator[Metric]:
        with connect(self.url) as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            by_status = _by_status(connection)
            durations = {name: _seconds(connection, name) for name in _QUERIES}
            today = _today(connection)
            rows = connection.execute(
                "SELECT provider, model, ok, count(*) AS calls,"
                " coalesce(sum(prompt_tokens), 0)::bigint AS prompt,"
                " coalesce(sum(completion_tokens), 0)::bigint AS completion,"
                " coalesce(sum(cost_usd), 0)::float8 AS cost"
                " FROM model_calls GROUP BY provider, model, ok"
            ).fetchall()
            latency = {
                (r["provider"], r["model"]): [float(x) for x in r["ms"]]
                for r in connection.execute(
                    "SELECT provider, model, array_agg(latency_ms) AS ms"
                    " FROM model_calls GROUP BY provider, model"
                ).fetchall()
            }
        yield from self._incidents(by_status, durations)
        yield from self._model(rows, latency, today)

    def _incidents(
        self, by_status: dict[str, int], durations: dict[str, list[float]]
    ) -> Iterator[Metric]:
        gauge = GaugeMetricFamily(
            PREFIX + "incidents", "Incidents by status", labels=["status"]
        )
        for status, count in by_status.items():
            gauge.add_metric([status], count)
        yield gauge
        rates = _rates(by_status)
        for key, text in (
            ("fix_rate", "Resolved incidents / incidents that are over"),
            ("escalation_rate", "Escalated incidents / incidents diagnosed"),
        ):
            # No incidents yet: no rate, rather than a made-up zero
            if rates[key] is not None:
                yield GaugeMetricFamily(PREFIX + key, text, value=rates[key])
        for name, text in (
            ("mttr", "Seconds from an incident being reported to resolved"),
            ("approval_wait", "Seconds from a proposal to a person's decision"),
            ("approval_to_resolved", "Seconds from an approval to resolved"),
        ):
            yield _histogram(f"{name}_seconds", text, durations[name], DURATION_BUCKETS)

    def _model(
        self,
        rows: list[dict[str, Any]],
        latency: dict[tuple[str, str], list[float]],
        today: int,
    ) -> Iterator[Metric]:
        calls = CounterMetricFamily(
            PREFIX + "model_calls", "Model calls", labels=["provider", "model", "ok"]
        )
        tokens = CounterMetricFamily(
            PREFIX + "model_tokens",
            "Tokens as reported by the model service",
            labels=["provider", "model", "direction"],
        )
        cost = CounterMetricFamily(
            PREFIX + "model_cost_usd",
            "Estimated cost in US dollars (calls with no price count as 0)",
            labels=["provider", "model"],
        )
        spent: dict[tuple[str, str], float] = {}
        for r in rows:
            who = [r["provider"], r["model"]]
            calls.add_metric([*who, "true" if r["ok"] else "false"], r["calls"])
            tokens.add_metric([*who, "prompt"], r["prompt"])
            tokens.add_metric([*who, "completion"], r["completion"])
            key = (r["provider"], r["model"])
            spent[key] = spent.get(key, 0.0) + r["cost"]
        for (provider, model), amount in spent.items():
            cost.add_metric([provider, model], amount)
        yield from (calls, tokens, cost)
        # One family with a series for each model: a name may appear only once
        seconds = HistogramMetricFamily(
            PREFIX + "model_call_latency_seconds",
            "Seconds a model call took",
            labels=["provider", "model"],
        )
        for (provider, model), values in latency.items():
            seconds.add_metric(
                [provider, model],
                *_buckets([v / 1000 for v in values], LATENCY_BUCKETS),
            )
        yield seconds
        yield GaugeMetricFamily(
            PREFIX + "model_calls_today", "Model calls today (UTC)", value=today
        )
        yield GaugeMetricFamily(
            PREFIX + "model_calls_daily_cap",
            "The most model calls allowed per day",
            value=MAX_CALLS_PER_DAY,
        )
