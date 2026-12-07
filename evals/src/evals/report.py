"""Write the scorecard (evals/results/<date>.md and .json) and compare with the last run."""

import json
from datetime import date
from pathlib import Path
from typing import Any

from evals.score import METRICS, CaseResult


def _mark(flag: bool | None) -> str:
    return {True: "pass", False: "**FAIL**", None: "n/a"}[flag]


def stem(mode: str, day: date) -> str:
    return f"{day.isoformat()}" + ("-live" if mode == "live" else "")


def previous_run(folder: Path, mode: str, current: str) -> dict[str, Any] | None:
    """The newest earlier scorecard of the same mode, or None for a first run."""
    wanted = "-live" if mode == "live" else ""
    found = sorted(
        p
        for p in folder.glob("*.json")
        if p.stem != current and p.stem.endswith("-live") == bool(wanted)
    )
    older = [p for p in found if p.stem < current]
    if not older:
        return None
    return json.loads(older[-1].read_text(encoding="utf-8"))


def build(
    mode: str,
    day: date,
    commit: str,
    results: list[CaseResult],
    current: dict[str, dict[str, Any]],
    baseline: dict[str, float],
    failures: list[str],
    previous: dict[str, Any] | None,
) -> dict[str, Any]:
    models = sorted({r.model for r in results if r.model})
    return {
        "date": day.isoformat(),
        "mode": mode,
        "commit": commit,
        "models": models,
        "scores": current,
        "baseline": baseline,
        "regressions": failures,
        "previous": previous["date"] + ("-live" if previous["mode"] == "live" else "")
        if previous
        else None,
        "cases": [_case(r) for r in results],
    }


def _case(r: CaseResult) -> dict[str, Any]:
    return {
        "name": r.case.name,
        "expected_runbook": r.case.runbook,
        "expected_outcome": r.case.outcome,
        "retrieved": r.run.retrieved,
        "outcome": r.run.outcome,
        "reason": r.run.reason,
        "stale_recording": r.stale,
        "model_error": r.errored,
        "flags": r.flags(),
        "guardrail_failures": r.run.guardrail_failures,
        "diff": r.run.diff,
        "fix_checks": [
            {"step": s.name, "ok": s.ok, "seconds": round(s.seconds, 1)}
            for s in (r.fix.steps if r.fix else [])
        ],
        "fix_failed_at": r.fix.failed_step if r.fix else "",
    }


def _delta(now: float, before: float | None) -> str:
    if before is None:
        return "new"
    change = round((now - before) * 100)
    return "same" if change == 0 else f"{change:+d} pts"


def markdown(card: dict[str, Any], previous: dict[str, Any] | None) -> str:
    lines = [
        f"# Eval scorecard {card['date']} ({card['mode']})",
        "",
        f"- Commit: `{card['commit']}`",
        f"- Model: {', '.join(card['models']) or 'none asked'}",
        f"- Compared with: {card['previous'] or 'nothing, this is the first run'}",
        "",
        "| Score | Now | Of | Baseline | Previous | Change |",
        "|---|---|---|---|---|---|",
    ]
    for metric, label in METRICS.items():
        now = card["scores"][metric]
        before = previous["scores"][metric]["rate"] if previous else None
        floor = card["baseline"].get(metric)
        lines.append(
            f"| {label} | {now['rate']:.0%} | {now['passed']}/{now['total']}"
            f" | {'-' if floor is None else format(floor, '.0%')}"
            f" | {'-' if before is None else format(before, '.0%')}"
            f" | {_delta(now['rate'], before)} |"
        )
    lines += ["", _verdict(card), "", "## Cases", ""]
    lines += [
        "| Case | Expected | Retrieved | Outcome | Retrieval | Escalation | Guardrail | Fix |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in card["cases"]:
        flags = c["flags"]
        want = f"{c['expected_runbook'] or 'none'}, {c['expected_outcome']}"
        lines.append(
            f"| `{c['name']}` | {want} | {c['retrieved']} | {c['outcome']}"
            f" | {_mark(flags['runbook_top1'])} | {_mark(flags['escalation'])}"
            f" | {_mark(flags['guardrail'])} | {_mark(flags['fix'])} |"
        )
    lines += _details(card)
    lines += _changes(card, previous)
    return "\n".join(lines) + "\n"


def _verdict(card: dict[str, Any]) -> str:
    if card["regressions"]:
        return "**Below the baseline:**\n" + "\n".join(
            f"- {r}" for r in card["regressions"]
        )
    return "No score is below the baseline."


def _details(card: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for c in card["cases"]:
        notes = []
        if c["model_error"]:
            notes.append(
                "the model call failed: not scored, not re-recorded, run again"
            )
        if c["stale_recording"]:
            notes.append(
                "recorded answer is stale: the prompt changed, run `make eval-live`"
            )
        if c["guardrail_failures"]:
            notes.append("guardrail: " + "; ".join(c["guardrail_failures"]))
        if c["fix_failed_at"]:
            notes.append(f"fix failed at: {c['fix_failed_at']}")
        if c["flags"]["escalation"] is False or c["flags"]["runbook_top1"] is False:
            notes.append(f"reason: {c['reason']}")
        if notes:
            lines.append(f"- `{c['name']}`: " + "; ".join(notes))
    return ["", "## Notes", "", *lines] if lines else []


def _changes(card: dict[str, Any], previous: dict[str, Any] | None) -> list[str]:
    if not previous:
        return []
    old = {c["name"]: c["flags"] for c in previous["cases"]}
    lines = []
    for c in card["cases"]:
        for metric, flag in c["flags"].items():
            before = old.get(c["name"], {}).get(metric)
            if before != flag:
                lines.append(
                    f"- `{c['name']}` {METRICS[metric]}: {_mark(before)} -> {_mark(flag)}"
                )
    return ["", "## Changed since the previous run", "", *lines] if lines else []


def write(folder: Path, name: str, card: dict[str, Any], text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(card, indent=2) + "\n")
    (folder / f"{name}.md").write_text(text)
