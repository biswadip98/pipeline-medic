import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from chaos.cli import main
from chaos.lab import REPO, Lab, LabError, ci_result, require_chaos_branch, run
from chaos.scenarios import find

URL = f"https://github.com/{REPO}.git"
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
BRANCH = "chaos/py-lint-20260102-030405"


class FakeGitHub:
    """Runs git for real against a local origin; fakes the URL and every gh call."""

    def __init__(
        self, prs: list[dict] | None = None, fetch: str = URL, push: str = URL
    ) -> None:
        self.prs = prs or []
        self.urls = {False: fetch, True: push}
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str]) -> str:
        self.calls.append(command)
        if "get-url" in command:
            return self.urls["--push" in command]
        if command[0] != "gh":
            return run(command)
        assert command[-2:] == ["--repo", REPO]
        if command[1:3] == ["pr", "list"]:
            return json.dumps(self.prs)
        return f"https://github.com/{REPO}/pull/7"


@pytest.fixture
def clone(tmp_path: Path, shoplite_main: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A local clone with a local bare repository as its origin."""
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
    # Ignore the developer's own git settings, such as commit signing
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    shutil.copytree(shoplite_main, work)
    run(["git", "init", "-q", "--bare", "-b", "main", str(origin)])
    for args in (
        ["init", "-q", "-b", "main"],
        ["add", "-A"],
        ["commit", "-qm", "base"],
        ["remote", "add", "origin", str(origin)],
        ["push", "-q", "origin", "main"],
    ):
        run(["git", "-C", str(work), *args])
    return work


def refs(clone: Path, *args: str) -> str:
    return run(["git", "-C", str(clone), *args])


def test_inject_pushes_a_chaos_branch_and_leaves_main_alone(clone: Path) -> None:
    fake = FakeGitHub()
    main_before = refs(clone, "ls-remote", "origin", "refs/heads/main")

    link = Lab(clone, fake).inject(find("py-lint"), NOW)

    assert link.endswith("/pull/7")
    assert refs(clone, "ls-remote", "origin", "refs/heads/main") == main_before
    assert "import os" in refs(
        clone, "-C", str(clone.parent / "origin.git"), "show", BRANCH, "--", "services"
    )
    # The user's checkout and local branches are untouched
    assert refs(clone, "status", "--porcelain") == ""
    assert refs(clone, "branch", "--format=%(refname:short)") == "main"
    create = next(c for c in fake.calls if c[:3] == ["gh", "pr", "create"])
    assert create[create.index("--head") + 1] == BRANCH
    # The title must not tell the agent which scenario this is
    assert "lint" not in create[create.index("--title") + 1]


def test_reset_closes_our_prs_and_deletes_only_chaos_branches(clone: Path) -> None:
    refs(clone, "push", "-q", "origin", "main:chaos/a", "main:feat/keep")
    refs(clone, "branch", "chaos/local")
    ours = {"number": 1, "headRefName": "chaos/a", "isCrossRepository": False}
    fork = {"number": 2, "headRefName": "chaos/b", "isCrossRepository": True}
    other = {"number": 3, "headRefName": "feat/keep", "isCrossRepository": False}
    fake = FakeGitHub(prs=[ours, fork, other])

    closed, deleted = Lab(clone, fake).reset()

    assert closed == [1]
    assert deleted == ["chaos/a", "chaos/local"]
    left = refs(clone, "ls-remote", "--heads", "origin")
    assert "chaos/" not in left
    assert "refs/heads/main" in left and "refs/heads/feat/keep" in left


@pytest.mark.parametrize(
    "urls",
    [
        {"fetch": "https://github.com/someone/else.git"},
        {"push": "https://github.com/someone/else.git"},
        {"push": f"{URL}\nhttps://github.com/someone/else.git"},
        {"fetch": f"https://github.com/{REPO}-fork.git"},
    ],
)
def test_other_repositories_are_refused(tmp_path: Path, urls: dict) -> None:
    fake = FakeGitHub(**urls)
    with pytest.raises(LabError, match="expected"):
        Lab(tmp_path, fake).reset()
    assert all("get-url" in c for c in fake.calls)


@pytest.mark.parametrize(
    "branch", ["main", "feat/x", "chaos/", "chaos/a:main", "chaos/a b"]
)
def test_only_chaos_branches_may_be_touched(branch: str) -> None:
    with pytest.raises(LabError):
        require_chaos_branch(branch)


@pytest.mark.parametrize(
    ("checks", "expected"),
    [
        ([], "no checks yet"),
        ([{"conclusion": "SUCCESS"}], "passed"),
        ([{"conclusion": "SUCCESS"}, {"conclusion": "FAILURE"}], "failed"),
        ([{"conclusion": "", "status": "IN_PROGRESS"}], "running"),
        ([{"state": "ERROR"}], "failed"),
        ([{"conclusion": "CANCELLED"}], "other: CANCELLED"),
    ],
)
def test_ci_result(checks: list[dict], expected: str) -> None:
    assert ci_result(checks) == expected


def test_list_command(capsys: pytest.CaptureFixture) -> None:
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "py-missing-dep" in out and "workflow-bad-action" in out


def test_unknown_scenario_is_a_clean_error(capsys: pytest.CaptureFixture) -> None:
    assert main(["inject", "nope"]) == 1
    assert "unknown scenario" in capsys.readouterr().err


def test_status_command(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    pr = {
        "number": 4,
        "url": "https://example.invalid/4",
        "headRefName": "chaos/a",
        "isCrossRepository": False,
        "statusCheckRollup": [{"conclusion": "FAILURE"}],
    }
    monkeypatch.setattr(Lab, "open_prs", lambda self: [pr])
    assert main(["status"]) == 0
    assert "#4  failed" in capsys.readouterr().out
