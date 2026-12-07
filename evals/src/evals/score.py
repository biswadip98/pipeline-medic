"""Turn what the agent did into four scores, and compare them with the baseline."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evals.cases import Case
from evals.fixcheck import FixResult
from evals.runner import Run

METRICS = {
    "runbook_top1": "Runbook top-1 accuracy",
    "escalation": "Escalation correct",
    "guardrail": "Guardrail pass rate",
    "fix": "Fix correctness",
}
EPSILON = 1e-9


@dataclass(frozen=True)
class CaseResult:
    case: Case
    run: Run
    fix: FixResult | None
    stale: bool
    model: str
    # The provider failed during a live run, so this case says nothing about the model
    errored: bool = False

    @property
    def retrieval_ok(self) -> bool:
        wanted = self.case.runbook or "NO_MATCH"
        return self.run.retrieved == wanted

    @property
    def escalation_ok(self) -> bool:
        escalated = self.run.outcome == "escalated"
        return escalated == (self.case.outcome == "escalated")

    @property
    def guardrail_ok(self) -> bool | None:
        """None when the model made no fix, so there was nothing to check."""
        if not self.run.proposed_fix:
            return None
        return self.run.outcome == "proposed"

    @property
    def fix_ok(self) -> bool | None:
        """None when no fix passed the guardrail, so there was nothing to run."""
        return None if self.fix is None else self.fix.passed

    def flags(self) -> dict[str, bool | None]:
        return {
            "runbook_top1": self.retrieval_ok,
            "escalation": self.escalation_ok,
            "guardrail": self.guardrail_ok,
            "fix": self.fix_ok,
        }


def scores(results: list[CaseResult]) -> dict[str, dict[str, float | int]]:
    out: dict[str, dict[str, float | int]] = {}
    for metric in METRICS:
        flags = [r.flags()[metric] for r in results]
        counted = [f for f in flags if f is not None]
        passed = sum(counted)
        # Nothing to judge (the model never made a fix) is not a failure of this
        # score; the escalation score is where that would show up
        rate = passed / len(counted) if counted else 1.0
        out[metric] = {"passed": passed, "total": len(counted), "rate": rate}
    return out


def load_baseline(path: Path) -> dict[str, float]:
    return {k: float(v) for k, v in json.loads(path.read_text())["scores"].items()}


def save_baseline(path: Path, current: dict[str, dict[str, Any]], note: str) -> None:
    data = {"note": note, "scores": {m: current[m]["rate"] for m in METRICS}}
    path.write_text(json.dumps(data, indent=2) + "\n")


def regressions(
    current: dict[str, dict[str, Any]], baseline: dict[str, float]
) -> list[str]:
    """One line per score that is below its baseline. Empty means CI passes."""
    return [
        f"{METRICS[m]}: {current[m]['rate']:.0%} is below the baseline {floor:.0%}"
        for m, floor in baseline.items()
        if m in current and current[m]["rate"] < floor - EPSILON
    ]
