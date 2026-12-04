"""The git and GitHub actions: inject, status, reset.

Safety rules live here: one fixed repository, and only chaos/* branches are
ever pushed or deleted.
"""

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from chaos.scenarios import Scenario

REPO = "biswadip98/shoplite"
BRANCH_PREFIX = "chaos/"
ALLOWED_URL = re.compile(
    rf"(https://github\.com/|git@github\.com:){re.escape(REPO)}(\.git)?/?"
)
DEFAULT_CLONE = Path(__file__).resolve().parents[3].parent / "shoplite"

Runner = Callable[[list[str]], str]


class LabError(Exception):
    """A command failed or a safety rule stopped us."""


def run(command: list[str]) -> str:
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise LabError(f"{' '.join(command)}\n{result.stderr.strip()}")
    return result.stdout.strip()


def clone_dir() -> Path:
    return Path(os.environ.get("SHOPLITE_DIR") or DEFAULT_CLONE)


def require_chaos_branch(branch: str) -> str:
    if not re.fullmatch(r"chaos/[A-Za-z0-9._-]+", branch):
        raise LabError(f"refusing to touch branch {branch!r}: only chaos/* is allowed")
    return branch


class Lab:
    def __init__(self, clone: Path, runner: Runner = run) -> None:
        self.clone = clone
        self.run = runner

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return self.run(["git", "-C", str(cwd or self.clone), *args])

    def gh(self, *args: str) -> str:
        return self.run(["gh", *args, "--repo", REPO])

    def check_origin(self) -> None:
        """Stop unless the clone fetches from and pushes to shoplite only."""
        fetch = self.git("remote", "get-url", "--all", "origin")
        push = self.git("remote", "get-url", "--push", "--all", "origin")
        for url in [*fetch.splitlines(), *push.splitlines()]:
            if not ALLOWED_URL.fullmatch(url):
                raise LabError(f"{self.clone}: origin is {url}, expected {REPO}")

    def inject(self, scenario: Scenario, now: datetime | None = None) -> str:
        """Push the broken change on a new branch and return the PR link."""
        self.check_origin()
        stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
        branch = require_chaos_branch(f"{BRANCH_PREFIX}{scenario.id}-{stamp}")
        self.git("fetch", "origin", "main")
        with tempfile.TemporaryDirectory() as tmp:
            # A separate worktree leaves the user's checkout untouched
            tree = Path(tmp) / "tree"
            self.git("worktree", "add", "-b", branch, str(tree), "origin/main")
            try:
                self._push_change(scenario, branch, tree)
            finally:
                self.git("worktree", "remove", "--force", str(tree))
                self.git("branch", "-D", branch)
        return self._open_pr(scenario, branch)

    def _push_change(self, scenario: Scenario, branch: str, tree: Path) -> None:
        self.git("apply", "--index", str(scenario.patch), cwd=tree)
        # Neutral wording: the agent reads commits and PRs, so they must not give the answer
        self.git("commit", "-m", f"chore({scenario.service}): update service", cwd=tree)
        self.git("push", "origin", f"HEAD:refs/heads/{branch}", cwd=tree)

    def _open_pr(self, scenario: Scenario, branch: str) -> str:
        return self.gh(
            "pr",
            "create",
            "--base",
            "main",
            "--head",
            branch,
            "--title",
            f"chore({scenario.service}): update service",
            "--body",
            f"Routine change to the {scenario.service} service.",
        )

    def open_prs(self) -> list[dict]:
        output = self.gh(
            "pr",
            "list",
            "--state",
            "open",
            "--limit",
            "200",
            "--json",
            "number,url,headRefName,isCrossRepository,statusCheckRollup",
        )
        # The repo is public: ignore fork PRs that merely use a chaos/ branch name
        return [
            pr
            for pr in json.loads(output)
            if pr["headRefName"].startswith(BRANCH_PREFIX)
            and not pr["isCrossRepository"]
        ]

    def remote_branches(self) -> list[str]:
        output = self.git(
            "ls-remote", "--heads", "origin", f"refs/heads/{BRANCH_PREFIX}*"
        )
        return [line.split("refs/heads/", 1)[1] for line in output.splitlines()]

    def reset(self) -> tuple[list[int], list[str]]:
        """Close chaos PRs and delete chaos branches, remote and local."""
        self.check_origin()
        closed = []
        for pr in self.open_prs():
            self.gh("pr", "close", str(pr["number"]))
            closed.append(pr["number"])
        remote = [require_chaos_branch(b) for b in self.remote_branches()]
        for branch in remote:
            self.git("push", "origin", "--delete", f"refs/heads/{branch}")
        listing = self.git(
            "for-each-ref", "--format=%(refname:short)", f"refs/heads/{BRANCH_PREFIX}"
        )
        local = [require_chaos_branch(b) for b in listing.splitlines()]
        for branch in local:
            self.git("branch", "-D", branch)
        return closed, sorted(set(remote) | set(local))


def ci_result(checks: list[dict]) -> str:
    """Boil GitHub's list of checks down to one word."""
    if not checks:
        return "no checks yet"
    # Check runs report `conclusion`; older commit statuses report `state`
    outcomes = [c.get("conclusion") or c.get("state") or "PENDING" for c in checks]
    if any(o in {"FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE"} for o in outcomes):
        return "failed"
    if any(o in {"PENDING", "EXPECTED"} for o in outcomes):
        return "running"
    if all(o in {"SUCCESS", "NEUTRAL", "SKIPPED"} for o in outcomes):
        return "passed"
    return "other: " + ", ".join(sorted(set(outcomes)))
