"""Is the fix correct? Apply it to the saved code and run the service's own checks.

The checks are the ones in shoplite's CI for the service. After the diff is
applied, a changed manifest gets its lockfile made by the same function the
backend uses after an approval (D28), so a fix is judged the way it would be run.
Commands get no credentials: only PATH and HOME.
"""

import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from backend.executor import LOCK_FILE_FOR, Stop, run_lock, tool_environment

from evals.cases import Case, Check

TIMEOUT_SECONDS = 600

COMMANDS: dict[Check, list[tuple[str, list[str]]]] = {
    "python": [
        ("uv sync --locked", ["uv", "sync", "--locked"]),
        ("ruff check", ["uv", "run", "--no-sync", "ruff", "check", "."]),
        (
            "ruff format --check",
            ["uv", "run", "--no-sync", "ruff", "format", "--check", "."],
        ),
        ("pytest", ["uv", "run", "--no-sync", "pytest"]),
    ],
    "node": [
        ("npm ci", ["npm", "ci", "--no-audit", "--no-fund"]),
        ("npm run lint", ["npm", "run", "lint"]),
        ("npm test", ["npm", "test"]),
    ],
    "docker": [("docker build", ["docker", "build", "--quiet", "."])],
}

# (command, folder) -> (ok, last lines of output)
Runner = Callable[[list[str], Path], tuple[bool, str]]
Lock = Callable[[Path, str], None]


@dataclass(frozen=True)
class Step:
    name: str
    ok: bool
    seconds: float
    output: str = ""


@dataclass(frozen=True)
class FixResult:
    passed: bool
    steps: list[Step] = field(default_factory=list)
    problem: str = ""

    @property
    def failed_step(self) -> str:
        if self.problem:
            return self.problem
        return next((s.name for s in self.steps if not s.ok), "")


def run_command(command: list[str], folder: Path) -> tuple[bool, str]:
    try:
        with tempfile.TemporaryDirectory() as config:
            env = {**tool_environment(Path(config)), "CI": "1"}
            done = subprocess.run(
                command,
                cwd=folder,
                env=env,
                capture_output=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
            )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, type(error).__name__
    text = (done.stdout + done.stderr).decode("utf-8", errors="replace")
    return done.returncode == 0, "\n".join(text.strip().splitlines()[-15:])


def _apply(folder: Path, diff: str, run: Runner) -> str:
    patch = folder / ".fix.patch"
    patch.write_text(diff if diff.endswith("\n") else diff + "\n", encoding="utf-8")
    ok, output = run(["git", "apply", "--whitespace=nowarn", str(patch)], folder)
    patch.unlink()
    return "" if ok else f"the diff does not apply: {output}"


def _changed_manifests(files_changed: list[str]) -> list[str]:
    return [f for f in files_changed if Path(f).name in LOCK_FILE_FOR]


def check_fix(
    case: Case,
    diff: str,
    files_changed: list[str],
    run: Runner = run_command,
    lock: Lock = run_lock,
) -> FixResult:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "repo"
        shutil.copytree(case.snapshot, root)
        problem = _apply(root, diff, run)
        if problem:
            return FixResult(False, problem=problem)
        for path in _changed_manifests(files_changed):
            try:
                lock((root / path).parent, Path(path).name)
            except Stop:
                return FixResult(
                    False, problem=f"could not make the lockfile for {path}"
                )
        steps: list[Step] = []
        service = root / "services" / case.service
        for check in case.checks:
            for name, command in COMMANDS[check]:
                started = time.monotonic()
                ok, output = run(command, service)
                steps.append(
                    Step(name, ok, time.monotonic() - started, "" if ok else output)
                )
                if not ok:
                    return FixResult(False, steps)
    return FixResult(True, steps)
