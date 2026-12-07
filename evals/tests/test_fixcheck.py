import difflib
from pathlib import Path

from backend.executor import Stop
from evals.fixcheck import check_fix, run_command

from evals.cases import CASES, Case, load_case

MAIN = "services/catalog/app/main.py"
# py-lint at its commit: the unused import is the second line of the file
CASE = load_case(CASES / "py-lint")


def git_only(log: list[list[str]]):
    """Applies diffs for real and pretends every other command works."""

    def run(command: list[str], folder: Path) -> tuple[bool, str]:
        log.append(command)
        if command[0] == "git":
            return run_command(command, folder)
        return True, ""

    return run


def make_diff(case: Case, path: str, old: str | None = None) -> str:
    """A real unified diff that adds a comment line at the top of a saved file."""
    lines = (case.snapshot / path).read_text().splitlines(keepends=True)
    new = ["# checked\n", *lines]
    shown = lines if old is None else [old, *lines[1:]]
    return "".join(difflib.unified_diff(shown, new, f"a/{path}", f"b/{path}", n=3))


def a_diff() -> str:
    return make_diff(CASE, MAIN)


def test_a_good_diff_is_applied_then_the_services_checks_run() -> None:
    log: list[list[str]] = []
    result = check_fix(CASE, a_diff(), [MAIN], git_only(log))
    assert result.passed
    assert [s.name for s in result.steps] == [
        "uv sync --locked",
        "ruff check",
        "ruff format --check",
        "pytest",
    ]


def test_a_diff_that_does_not_apply_fails_before_any_check() -> None:
    log: list[list[str]] = []
    bad = make_diff(CASE, MAIN, old="not the first line\n")
    result = check_fix(CASE, bad, [MAIN], git_only(log))
    assert not result.passed and "does not apply" in result.problem
    assert all(c[0] == "git" for c in log)


def test_the_first_failing_check_stops_the_rest() -> None:
    def run(command: list[str], folder: Path) -> tuple[bool, str]:
        if command[0] == "git":
            return run_command(command, folder)
        return "pytest" not in command, "boom"

    result = check_fix(CASE, a_diff(), [MAIN], run)
    assert not result.passed and result.failed_step == "pytest"
    assert result.steps[-1].output == "boom"


def test_a_changed_manifest_gets_its_lockfile_made_first() -> None:
    made: list[tuple[str, str]] = []
    case = load_case(CASES / "py-missing-dep")
    manifest = "services/catalog/pyproject.toml"
    diff = make_diff(case, manifest)
    order: list[str] = []

    def run(command: list[str], folder: Path) -> tuple[bool, str]:
        order.append(command[0])
        return run_command(command, folder) if command[0] == "git" else (True, "")

    def lock(folder: Path, name: str) -> None:
        order.append("lock")
        made.append((folder.name, name))

    assert check_fix(case, diff, [manifest], run, lock).passed
    assert made == [("catalog", "pyproject.toml")]
    assert order.index("lock") < order.index("uv")


def test_a_failed_lock_step_is_a_failed_fix() -> None:
    case = load_case(CASES / "py-missing-dep")
    manifest = "services/catalog/pyproject.toml"
    diff = make_diff(case, manifest)

    def lock(folder: Path, name: str) -> None:
        raise Stop("lock_failed")

    result = check_fix(case, diff, [manifest], git_only([]), lock)
    assert not result.passed and "lockfile" in result.problem


def test_the_saved_snapshot_is_never_changed_by_a_check() -> None:
    before = (CASE.snapshot / MAIN).read_text()
    check_fix(CASE, a_diff(), [MAIN], git_only([]))
    assert (CASE.snapshot / MAIN).read_text() == before


def test_checks_run_with_no_credentials(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_not_a_real_key")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_not_a_real_token")
    ok, output = run_command(["env"], Path("."))
    assert ok and "gsk_" not in output and "ghp_" not in output
