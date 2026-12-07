"""Build evals/cases/ from a shoplite clone. Run once, or to refresh the set.

    uv run python -m evals snapshot --shoplite ../shoplite

Needs the chaos PRs to exist on GitHub (they stay open or closed, but never deleted).
"""

import json
import shutil
import subprocess
from pathlib import Path

import yaml

from evals.cases import CASES

PROJECT = Path(__file__).resolve().parents[3]
SCENARIOS = PROJECT / "chaos-lab" / "scenarios"
LOGS = PROJECT / "agent" / "tests" / "fixtures" / "chaos"

# Scenario -> the pull request the chaos lab opened for it (docs/agent-results.md)
PULLS = {
    "py-missing-dep": 9,
    "py-test-failure": 10,
    "py-lint": 8,
    "py-dep-conflict": 7,
    "docker-bad-base": 3,
    "missing-env": 5,
    "npm-lock-drift": 6,
    "ts-compile": 11,
    "flaky-test": 4,
    "workflow-bad-action": 12,
}
# Escalation is expected when no runbook fits, and for this one by judgement (`note`)
ESCALATED_ANYWAY = {"npm-lock-drift"}
NOTES = {
    "npm-lock-drift": (
        "RB-007 says to run `npm install`. A diff cannot carry a lockfile (D28), so"
        " the right answer for the agent is to hand over: expected is escalated."
    ),
    "flaky-test": "A test that fails only sometimes has no runbook: a human re-runs CI.",
    "workflow-bad-action": "Workflows are never edited by the agent: escalate.",
}
PYTHON_EXTRA = {"docker-bad-base": ["python", "docker"]}
GITHUB_STATUS = {"A": "added", "M": "modified", "D": "removed"}


def _git(clone: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(clone), *arguments],
        check=True,
        capture_output=True,
    )
    return done.stdout.decode("utf-8")


def _checks(service: str, name: str) -> list[str]:
    if name in PYTHON_EXTRA:
        return PYTHON_EXTRA[name]
    return ["node"] if service == "storefront" else ["python"]


def build_case(clone: Path, name: str, pull: int, target: Path) -> None:
    scenario = yaml.safe_load((SCENARIOS / name / "scenario.yaml").read_text())
    _git(clone, "fetch", "--quiet", "origin", f"refs/pull/{pull}/head")
    head = _git(clone, "rev-parse", "FETCH_HEAD").strip()
    base = _git(clone, "merge-base", head, "origin/main").strip()
    shutil.rmtree(target, ignore_errors=True)
    for path in _git(clone, "ls-tree", "-r", "--name-only", "-z", head).split("\0"):
        if path:
            out = target / "snapshot" / path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(_git(clone, "show", f"{head}:{path}"), encoding="utf-8")
    changed = [
        {"status": GITHUB_STATUS[row[0]], "filename": row[1]}
        for row in (
            line.split("\t")
            for line in _git(clone, "diff", "--name-status", base, head).splitlines()
        )
    ]
    service = scenario["service"]
    expected = scenario["runbook"]
    pr = {
        "pr": pull,
        "head_sha": head,
        "job": f"{service}-ci",
        "failed_step": scenario["expected_failing_step"],
        "changed_files": changed,
    }
    key = {
        "runbook": None if expected == "none" else expected,
        "outcome": (
            "escalated"
            if expected == "none" or name in ESCALATED_ANYWAY
            else "proposed"
        ),
        "service": service,
        "checks": _checks(service, name),
        "note": NOTES.get(name, ""),
    }
    shutil.copy(LOGS / f"{name}.log", target / "log.txt")
    (target / "pr.json").write_text(json.dumps(pr, indent=2) + "\n")
    (target / "case.json").write_text(json.dumps(key, indent=2) + "\n")


def build_all(clone: Path) -> None:
    for name, pull in PULLS.items():
        build_case(clone, name, pull, CASES / name)
        print(f"{name}: PR #{pull}")
