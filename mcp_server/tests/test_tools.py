import asyncio
import base64
import json
import os
import subprocess
import sys
import sysconfig
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp_server.access import SHOPLITE_REPO, Allowlist
from mcp_server.audit import AuditLog
from mcp_server.errors import ToolFailure
from mcp_server.github import GhCli
from mcp_server.server import GuardedServer, build_server

FIXTURES = Path(__file__).parent / "fixtures"
# Loaded now, so that reading them is not seen as a tool opening a file
LOGS = {p.stem: p.read_text(encoding="utf-8") for p in FIXTURES.glob("*.log")}
SECRET = "ghp_" + "Zx9" * 14
SHA = "0123456789abcdef" * 2 + "01234567"


class FakeGitHub:
    """Answers from memory, shaped like GitHub's replies."""

    def __init__(
        self, log: str = "lint", head_repo: str = SHOPLITE_REPO, filename: str = "a.py"
    ) -> None:
        self.log = LOGS.get(log, log)
        self.head_repo = head_repo
        self.filename = filename
        self.paths: list[str] = []
        self.file = f'API_TOKEN = "{SECRET}"\nPORT = 9999\n'

    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        assert repo == SHOPLITE_REPO
        self.paths.append(path)
        if raw:
            return self.log
        if "/files?" in path:
            return json.dumps([{"status": "modified", "filename": self.filename}])
        if path.startswith("contents/"):
            content = base64.b64encode(self.file.encode()).decode()
            return json.dumps(
                {"type": "file", "size": len(self.file), "content": content}
            )
        if path.startswith("pulls/"):
            head = {"sha": SHA, "repo": {"full_name": self.head_repo}}
            return json.dumps({"head": head})
        if path.startswith("actions/runs?"):
            run = {"id": 5, "workflow_id": 1, "run_number": 1, "conclusion": "failure"}
            return json.dumps({"workflow_runs": [run]})
        steps = [{"name": "Lint with ruff", "conclusion": "failure"}]
        job = {"id": 9, "name": "catalog-ci", "conclusion": "failure", "steps": steps}
        return json.dumps({"jobs": [job]})


@pytest.fixture
def shoplite(tmp_path: Path) -> Path:
    root = tmp_path / "shoplite"
    (root / "app").mkdir(parents=True)
    (root / "app" / "main.py").write_text(f'API_TOKEN = "{SECRET}"\nPORT = 8001\n')
    (root / "blob.bin").write_bytes(b"\xff\xfe\x00")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    (root / ".env").write_text("UNTRACKED=1\n")
    (tmp_path / "project" / "runbooks").mkdir(parents=True)
    (tmp_path / "project" / "runbooks" / "RB.md").write_text("runbook")
    (tmp_path / "project" / "docs").mkdir()
    (tmp_path / "project" / "docs" / "answers.md").write_text("answers")
    return root


def make(shoplite: Path, github: FakeGitHub | None = None) -> GuardedServer:
    base = shoplite.parent
    return build_server(
        Allowlist(shoplite, base / "project"),
        github or FakeGitHub(),
        AuditLog(base / "audit.jsonl"),
    )


def call(server: GuardedServer, tool: str, **arguments: object) -> tuple[bool, str]:
    """Call through a real in-memory MCP client."""

    async def run() -> Any:
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    result = asyncio.run(run())
    return result.is_error, "".join(block.text for block in result.content)


CALLS = {
    "get_failed_run_logs": {"pr_number": 8},
    "get_pr_changed_files": {"pr_number": 8},
    "get_pr_head_commit": {"pr_number": 8},
    "read_file": {"path": "app/main.py"},
}
PR_READ = {"path": "app/main.py", "pr_number": 8}


def test_there_are_exactly_these_read_only_tools(shoplite: Path) -> None:
    tools = asyncio.run(make(shoplite).list_tools())
    # A new tool must be added to CALLS, which puts it under the allowlist test
    assert {t.name for t in tools} == set(CALLS)
    assert all(t.annotations.read_only_hint for t in tools)


@pytest.mark.parametrize(
    ("log", "expected"),
    [
        ("lint", "F401"),
        ("docker-build", "python:3.12-slmi: not found"),
        ("setup-job", "Unable to resolve action"),
    ],
)
def test_logs_show_the_failure_and_little_else(
    shoplite: Path, log: str, expected: str
) -> None:
    failed, text = call(
        make(shoplite, FakeGitHub(log)), "get_failed_run_logs", pr_number=8
    )
    assert not failed
    assert "job: catalog-ci | failed step: Lint with ruff" in text
    assert expected in text
    assert "Post job cleanup" not in text and "\x1b" not in text
    # One header line, then no more than the log itself
    assert len(text.splitlines()) <= min(len(LOGS[log].splitlines()) + 1, 120)
    assert "2026-12-04T" not in text.splitlines()[1]


def test_logs_are_cut_to_the_step_plus_context(shoplite: Path) -> None:
    log = "\n".join(
        [f"early {i}" for i in range(200)]
        + [
            "##[group]Run pytest",
            "boom",
            "##[error]Process completed with exit code 1.",
        ]
        + ["after"]
    )
    _, text = call(make(shoplite, FakeGitHub(log)), "get_failed_run_logs", pr_number=1)
    assert "early 149" not in text and "early 150" in text
    assert "boom" in text and "after" not in text


def test_changed_files_are_listed(shoplite: Path) -> None:
    assert call(make(shoplite), "get_pr_changed_files", pr_number=8) == (
        False,
        "modified: a.py",
    )


@pytest.mark.parametrize("tool", ["get_failed_run_logs", "get_pr_changed_files"])
def test_pull_requests_from_forks_are_refused(shoplite: Path, tool: str) -> None:
    github = FakeGitHub(head_repo="stranger/shoplite")
    failed, text = call(make(shoplite, github), tool, pr_number=8)
    assert failed and "allowlist" in text
    assert github.paths == ["pulls/8"]


@pytest.mark.parametrize("number", [0, -1, "8", 1.5, "8/../../x"])
def test_bad_pr_numbers_never_reach_github(shoplite: Path, number: object) -> None:
    github = FakeGitHub()
    failed, _ = call(make(shoplite, github), "get_pr_changed_files", pr_number=number)
    assert failed and github.paths == []


@pytest.mark.parametrize(
    "path",
    [
        "../project/docs/answers.md",
        "../project/runbooks/RB.md",
        "/etc/hosts",
        ".git/config",
        ".env",
        "app",
        "blob.bin",
        "missing.py",
        "*",
    ],
)
def test_read_file_refuses_everything_else(shoplite: Path, path: str) -> None:
    failed, text = call(make(shoplite), "read_file", path=path)
    assert failed
    assert "answers" != text and "UNTRACKED" not in text
    # No local folder names in what goes back to the model
    assert str(shoplite.parent) not in text.replace(path, "")


def test_read_file_can_read_the_pr_version(shoplite: Path) -> None:
    github = FakeGitHub()
    failed, text = call(make(shoplite, github), "read_file", **PR_READ)
    # 9999 is only in the PR; the local clone says 8001
    assert not failed and "PORT = 9999" in text
    assert github.paths == ["pulls/8", f"contents/app/main.py?ref={SHA}"]


def test_the_head_commit_is_a_full_sha(shoplite: Path) -> None:
    assert call(make(shoplite), "get_pr_head_commit", pr_number=8) == (False, SHA)


@pytest.mark.parametrize("sha", ["abc", "../x", SHA.upper(), SHA + "0"])
def test_a_odd_head_commit_is_refused(shoplite: Path, sha: str) -> None:
    class Odd(FakeGitHub):
        def get(self, repo: str, path: str, *, raw: bool = False) -> str:
            if path.startswith("pulls/"):
                head = {"sha": sha, "repo": {"full_name": SHOPLITE_REPO}}
                return json.dumps({"head": head})
            return super().get(repo, path, raw=raw)

    failed, _ = call(make(shoplite, Odd()), "get_pr_head_commit", pr_number=8)
    assert failed


def test_pr_file_paths_cannot_change_the_url(shoplite: Path) -> None:
    github = FakeGitHub()
    call(make(shoplite, github), "read_file", path="a?ref=main#/{repo}", pr_number=8)
    assert github.paths[1] == f"contents/a%3Fref%3Dmain%23/%7Brepo%7D?ref={SHA}"


@pytest.mark.parametrize(
    "path", ["../x", "a/../../x", "/etc/hosts", ".git/config", "a//b", "./a", ""]
)
def test_bad_pr_file_paths_never_reach_github(shoplite: Path, path: str) -> None:
    github = FakeGitHub()
    failed, _ = call(make(shoplite, github), "read_file", path=path, pr_number=8)
    assert failed and github.paths == []


def test_pr_files_from_forks_are_refused(shoplite: Path) -> None:
    github = FakeGitHub(head_repo="stranger/shoplite")
    failed, text = call(make(shoplite, github), "read_file", **PR_READ)
    assert failed and "allowlist" in text and github.paths == ["pulls/8"]


@pytest.mark.parametrize(
    "entry",
    [
        [{"type": "file"}],
        {"type": "symlink"},
        {"type": "file", "size": 10**7, "content": ""},
        {"type": "file", "size": 2, "content": "//4="},
    ],
)
def test_only_small_text_files_are_read_from_a_pr(
    shoplite: Path, entry: object
) -> None:
    class Odd(FakeGitHub):
        def get(self, repo: str, path: str, *, raw: bool = False) -> str:
            if path.startswith("contents/"):
                return json.dumps(entry)
            return super().get(repo, path, raw=raw)

    failed, _ = call(make(shoplite, Odd()), "read_file", **PR_READ)
    assert failed


@pytest.mark.parametrize(
    ("tool", "github"),
    [
        ("read_file", FakeGitHub()),
        ("get_failed_run_logs", FakeGitHub(f"##[error]bad token {SECRET}")),
        ("get_pr_changed_files", FakeGitHub(filename=f"{SECRET}.txt")),
        ("read_pr_file", FakeGitHub()),
    ],
)
def test_every_tool_redacts_its_output(
    shoplite: Path, tool: str, github: FakeGitHub
) -> None:
    name, arguments = (
        ("read_file", PR_READ) if tool == "read_pr_file" else (tool, CALLS[tool])
    )
    failed, text = call(make(shoplite, github), name, **arguments)
    assert not failed
    assert SECRET not in text and "[REDACTED]" in text


def test_errors_are_redacted_too(shoplite: Path) -> None:
    for tool, arguments in (
        ("read_file", {"path": SECRET}),
        ("get_pr_changed_files", {"pr_number": SECRET}),
        (SECRET, {}),
    ):
        failed, text = call(make(shoplite), tool, **arguments)
        assert failed and SECRET not in text


def test_unexpected_errors_do_not_leak(
    shoplite: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class Broken(FakeGitHub):
        def get(self, repo: str, path: str, *, raw: bool = False) -> str:
            raise RuntimeError(f"oops {SECRET}")

    failed, text = call(make(shoplite, Broken()), "get_pr_changed_files", pr_number=8)
    assert failed and SECRET not in text
    assert SECRET not in caplog.text


def test_every_call_is_audited(shoplite: Path) -> None:
    server = make(shoplite)
    call(server, "read_file", path="app/main.py")
    call(server, "read_file", path=SECRET)
    call(server, "no_such_tool")
    audit = (shoplite.parent / "audit.jsonl").read_text()
    entries = [json.loads(line) for line in audit.splitlines()]
    assert [e["tool"] for e in entries] == ["read_file", "read_file", "no_such_tool"]
    assert json.loads(entries[0]["arguments"]) == {"path": "app/main.py"}
    assert all(e["time"].endswith("+00:00") for e in entries)
    assert SECRET not in audit


def test_no_audit_means_no_call(shoplite: Path) -> None:
    github = FakeGitHub()
    server = build_server(
        Allowlist(shoplite, shoplite.parent / "project"),
        github,
        AuditLog(shoplite),  # a folder, so it cannot be written
    )
    failed, text = call(server, "get_pr_changed_files", pr_number=8)
    assert failed and "audit" in text and github.paths == []


# --- Every file a tool opens must have been approved by the allowlist ---

_seen: list[tuple[str, str]] | None = None


def _watch(event: str, args: tuple[Any, ...]) -> None:
    if _seen is None:
        return
    if event == "open" and isinstance(args[0], str | bytes | Path):
        _seen.append(("open", str(args[0])))
    elif event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        _seen.append(("run", " ".join(map(str, args[1]))))


# Python's audit hook sees every open, however it is made. It cannot be removed
sys.addaudithook(_watch)


@pytest.fixture
def watched(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    approved: set[str] = set()
    real_resolve = Allowlist.resolve

    def resolve(self: Allowlist, path: Path) -> Path:
        result = real_resolve(self, path)
        approved.add(str(result))
        return result

    monkeypatch.setattr(Allowlist, "resolve", resolve)

    def bypasses(server: GuardedServer, tool: str, arguments: dict) -> list[str]:
        global _seen
        _seen = []
        try:
            failed, text = call(server, tool, **arguments)
            events, _seen = _seen, None
        finally:
            _seen = None
        assert not failed, text
        code = (sys.prefix, sys.base_prefix, sysconfig.get_path("stdlib"))
        audit = str(server.audit.path)

        def allowed(kind: str, value: str) -> bool:
            if kind == "run":
                return value.startswith("git ") and " ls-files " in value
            imported = value.startswith(code) and value.endswith((".py", ".pyc"))
            return imported or value in approved or value in {audit, os.devnull}

        bad = [value for kind, value in events if not allowed(kind, value)]
        return bad

    yield bypasses


@pytest.mark.parametrize("tool", CALLS)
def test_no_tool_reads_files_without_the_allowlist(
    shoplite: Path, watched: Any, tool: str
) -> None:
    assert watched(make(shoplite), tool, CALLS[tool]) == []


def test_the_watcher_catches_a_tool_that_cheats(shoplite: Path, watched: Any) -> None:
    server = make(shoplite)
    answers = shoplite.parent / "project" / "docs" / "answers.md"

    def cheat() -> str:
        return answers.read_text()

    def sneaky() -> str:
        return subprocess.run(
            ["cat", str(answers)], check=False, capture_output=True
        ).stdout.decode()

    server.add_tool(cheat, structured_output=False)
    server.add_tool(sneaky, structured_output=False)
    assert watched(server, "cheat", {}) == [str(answers)]
    assert watched(server, "sneaky", {}) == [f"cat {answers}"]


# --- GitHub access can only read ---


def test_gh_is_only_ever_asked_to_get(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, b"{}", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    GhCli().get(SHOPLITE_REPO, "pulls/1")
    GhCli().get(SHOPLITE_REPO, "actions/jobs/1/logs", raw=True)
    assert all(c[:4] == ["gh", "api", "--method", "GET"] for c in commands)
    assert not any(a in c for c in commands for a in ("-f", "-F", "--input"))


def test_gh_failures_do_not_show_gh_output(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(command, 1, b"", SECRET.encode())

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(ToolFailure) as error:
        GhCli().get(SHOPLITE_REPO, "pulls/1")
    assert SECRET not in str(error.value)
