"""The eval set: one folder per chaos scenario under evals/cases/.

    case.json      the answer key: expected runbook and outcome, which checks to run
    pr.json        what GitHub would say about the PR (commit, changed files, failed job)
    log.txt        the failed CI log, as saved from the real run
    snapshot/      shoplite's files at the PR's commit

Only pr.json, log.txt and snapshot/ are ever shown to the agent (through a fake
GitHub). case.json is the answer key and never leaves this package.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
RECORDINGS = ROOT / "recordings"
RESULTS = ROOT / "results"
BASELINE = ROOT / "baseline.json"

Outcome = Literal["proposed", "escalated"]
Check = Literal["python", "node", "docker"]


@dataclass(frozen=True)
class Case:
    name: str
    folder: Path
    # None means no runbook covers this failure
    runbook: str | None
    outcome: Outcome
    service: str
    checks: tuple[Check, ...]
    note: str
    pr: int
    head_sha: str
    job: str
    failed_step: str
    changed_files: tuple[tuple[str, str], ...]

    @property
    def log(self) -> str:
        return (self.folder / "log.txt").read_text(encoding="utf-8")

    @property
    def snapshot(self) -> Path:
        return self.folder / "snapshot"


def load_case(folder: Path) -> Case:
    key = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    pr = json.loads((folder / "pr.json").read_text(encoding="utf-8"))
    return Case(
        name=folder.name,
        folder=folder,
        runbook=key["runbook"],
        outcome=key["outcome"],
        service=key["service"],
        checks=tuple(key["checks"]),
        note=key.get("note", ""),
        pr=pr["pr"],
        head_sha=pr["head_sha"],
        job=pr["job"],
        failed_step=pr["failed_step"],
        changed_files=tuple((f["status"], f["filename"]) for f in pr["changed_files"]),
    )


def load_cases(folder: Path = CASES) -> list[Case]:
    return [load_case(p) for p in sorted(folder.iterdir()) if p.is_dir()]
