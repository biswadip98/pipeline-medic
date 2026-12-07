"""The executor with a real local git remote, a fake GitHub and the test database."""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from backend.executor import Executor, Stop
from backend.github_app import FULL_NAME, GitHubError
from fastapi.testclient import TestClient

from helpers.backend_support import (
    Agent,
    FakeMemories,
    add_user,
    record,
    rows,
)

MAIN = "services/catalog/app/main.py"


FIX = f"--- a/{MAIN}\n+++ b/{MAIN}\n@@ -1,2 +1,1 @@\n-import os\n import sys\n"


WORKFLOW_FIX = (
    "--- a/.github/workflows/ci.yml\n+++ b/.github/workflows/ci.yml\n"
    "@@ -1 +1 @@\n-name: ci\n+name: pwned\n"
)


TOML = "services/catalog/pyproject.toml"


TOML_FIX = f'--- a/{TOML}\n+++ b/{TOML}\n@@ -1 +1 @@\n-name = "a"\n+name = "b"\n'


# Tests have no real upstream, so every `git` call needs an identity
GIT = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
    "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=GIT, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@dataclass
class Remote:
    """A bare repo with `main` and a broken PR branch."""

    path: Path
    head_sha: str
    main_sha: str

    def branches(self) -> set[str]:
        out = git(self.path, "for-each-ref", "--format=%(refname:short)", "refs/heads")
        return set(out.split())

    def show(self, branch: str, path: str) -> str:
        return git(self.path, "show", f"{branch}:{path}")

    def files(self, branch: str) -> set[str]:
        return set(git(self.path, "ls-tree", "-r", "--name-only", branch).split())


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    bare, work = tmp_path / "shoplite.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(tmp_path, "clone", "-q", str(bare), str(work))
    for name, text in {
        MAIN: "import os\nimport sys\n",
        ".github/workflows/ci.yml": "name: ci\n",
        TOML: 'name = "a"\n',
    }.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "base")
    git(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    main_sha = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-q", "-b", "chaos/run-abc")
    (work / "services/catalog/NOTE").write_text("broken\n")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "break it")
    git(work, "push", "-q", "origin", "chaos/run-abc")
    return Remote(bare, git(work, "rev-parse", "HEAD"), main_sha)


class Died(BaseException):
    """The process was killed. Not an Exception, so nothing in the executor catches it."""


class FakeHub:
    """GitHub, as the executor sees it. Writes nothing anywhere but the local remote."""

    def __init__(self, remote: Remote) -> None:
        self.remote_url = str(remote.path)
        self.pr_head = remote.head_sha
        self.pr_state = "open"
        self.pr_repo = FULL_NAME
        self.opened: list[dict[str, str]] = []
        self.ci = ["success"]
        self.ci_calls = 0
        self.ci_error = False
        self.die_in: str | None = None
        # The merge of the fix PR into the broken PR's branch, and CI after it
        self.merged = False
        self.merge_sha: str | None = None
        self.merge_calls: list[tuple[int, str]] = []
        self.merge_error: int | None = None
        self.default = "main"
        self.target_ci = ["success"]
        self.target_calls = 0
        self.fix_head: str | None = None
        self.broken_ref = "chaos/run-abc"

    def git_env(self) -> dict[str, str]:
        return {}

    def pull_request(self, number: int) -> dict[str, Any]:
        if self.opened and number == 100:
            return {
                "head_sha": self.fix_head or self.opened[0]["sha"],
                "head_ref": "x",
                "state": "closed" if self.merged else "open",
                "head_repo": FULL_NAME,
                "base_ref": self.opened[0]["base"],
                "merged": self.merged,
                "merge_commit_sha": self.merge_sha,
            }
        return {
            "state": self.pr_state,
            "head_ref": self.broken_ref,
            "head_sha": self.pr_head,
            "head_repo": self.pr_repo,
            "base_ref": "main",
            "merged": False,
            "merge_commit_sha": None,
        }

    def default_branch(self) -> str:
        return self.default

    def merge_pull(self, number: int, expected_head_sha: str) -> str:
        self.merge_calls.append((number, expected_head_sha))
        if self.die_in == "merge_pull":
            raise Died
        if self.merge_error:
            raise GitHubError("refused", self.merge_error)
        if expected_head_sha != self.opened[0]["sha"]:
            raise GitHubError("head changed", 409)
        self.merged = True
        self.merge_sha = "c" * 40
        # The broken PR's branch now ends at the merge commit
        self.pr_head = self.merge_sha
        if self.die_in == "after_merge":
            raise Died
        return self.merge_sha

    def find_open_pull(self, branch: str) -> dict[str, Any] | None:
        mine = [p for p in self.opened if p["head"] == branch]
        return {"number": 100, "url": mine[0]["url"]} if mine else None

    def open_pull(self, head: str, base: str, title: str, body: str) -> dict[str, Any]:
        if self.die_in == "open_pull":
            raise Died
        url = f"https://example.test/pull/{100 + len(self.opened)}"
        self.opened.append(
            {
                "head": head,
                "base": base,
                "title": title,
                "body": body,
                "url": url,
                "sha": "",
            }
        )
        return {"number": 100 + len(self.opened) - 1, "url": url}

    def ci_state(self, sha: str) -> str:
        if self.die_in == "ci_state":
            raise Died
        if self.ci_error:
            raise GitHubError("down")
        if sha == self.merge_sha:
            if self.die_in == "target_ci":
                raise Died
            self.target_calls += 1
            return self.target_ci[min(self.target_calls - 1, len(self.target_ci) - 1)]
        self.opened[-1]["sha"] = sha
        state = self.ci[min(self.ci_calls, len(self.ci) - 1)]
        self.ci_calls += 1
        return state


@dataclass
class Lock:
    """A stand-in for uv/npm: writes the lockfile next to the manifest."""

    calls: list[tuple[str, str]] = field(default_factory=list)
    fail: bool = False
    extra: str | None = None

    def __call__(self, directory: Path, manifest: str) -> None:
        self.calls.append((directory.name, manifest))
        if self.fail:
            raise Stop("lock_failed")
        (directory / "uv.lock").write_text("locked\n")
        if self.extra:
            (directory / self.extra).write_text("surprise\n")


@dataclass
class Trigger:
    """What the API calls after an approval: run now, or only remember the call."""

    run: Callable[[UUID], None]
    auto: bool = True
    seen: list[UUID] = field(default_factory=list)

    def __call__(self, incident_id: UUID) -> None:
        self.seen.append(incident_id)
        if self.auto:
            self.run(incident_id)


@dataclass
class Scene:
    client: TestClient
    url: str
    remote: Remote
    hub: FakeHub
    lock: Lock
    executor: Executor
    trigger: Trigger
    incident: UUID
    proposal: UUID
    diff_hash: str
    bob: dict[str, str]

    def approve(self) -> Any:
        body = {"proposal_id": str(self.proposal), "proposal_hash": self.diff_hash}
        return self.client.post(
            f"/incidents/{self.incident}/approve", json=body, headers=self.bob
        )

    def execution(self) -> dict[str, Any]:
        [row] = rows(self.url, "SELECT * FROM executions")
        return row

    def status(self) -> str:
        return rows(self.url, "SELECT status FROM incidents")[0]["status"]

    @property
    def branch(self) -> str:
        return f"fix/incident-{self.incident}"


@pytest.fixture
def build(
    make: Callable[..., TestClient], database_url: str, remote: Remote
) -> Callable[..., Scene]:
    def scene(
        diff: str = FIX,
        *,
        auto: bool = True,
        ttl_minutes: int = 30,
        memories: Callable[[], Any] | None = None,
        signature: str | None = "F401 unused import",
    ) -> Scene:
        hub, lock = FakeHub(remote), Lock()
        executor = Executor(
            database_url,
            lambda: hub,
            timedelta(minutes=ttl_minutes),
            lock=lock,
            poll_seconds=0,
            ci_timeout_seconds=5,
            sleep=lambda s: None,
            memories=memories,
        )
        trigger = Trigger(executor, auto)
        files = [MAIN]
        agent = Agent(
            record(
                head_sha=remote.head_sha,
                proposal={"fix_diff": diff, "files_changed": files},
                signature=signature,
            )
        )
        client = make(agent, live_head=lambda pr: remote.head_sha, execute=trigger)
        bob = add_user(database_url, "bob", "approver")
        incident = UUID(client.post("/incidents", json={"pr_number": 8}).json()["id"])
        [proposal] = rows(database_url, "SELECT id, diff_sha256 FROM proposals")
        return Scene(
            client,
            database_url,
            remote,
            hub,
            lock,
            executor,
            trigger,
            incident,
            proposal["id"],
            proposal["diff_sha256"],
            bob,
        )

    return scene


@pytest.fixture
def scene_with_memory(
    build: Callable[..., Any],
) -> Callable[..., tuple[Any, FakeMemories]]:
    def go(**options: Any) -> tuple[Any, FakeMemories]:
        memories = FakeMemories()
        return build(memories=lambda: memories, **options), memories

    return go
