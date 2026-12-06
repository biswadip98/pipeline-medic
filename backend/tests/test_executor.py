"""The executor with a real git remote (a local bare repo), a fake GitHub and the
test database. No network. The model is not involved: the proposal is a fixed diff."""

import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from backend.app import create_app
from backend.db import connect
from backend.events import read_changes
from backend.executor import Executor, Stop, forbidden, load_approved
from backend.github_app import FULL_NAME, GitHubError
from backend.worker import ResumeWorker
from fastapi.testclient import TestClient
from support import SECRET, Agent, FakeMemories, actions, add_user, record, rows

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


# ---- the happy path


def test_an_approval_opens_one_fix_pr_and_verifies_it(
    build: Callable[..., Scene], remote: Remote
) -> None:
    s = build()
    assert s.approve().status_code == 201
    assert s.status() == "resolved"
    row = s.execution()
    assert (
        row["status"],
        row["ci_state"],
        row["target_ci_state"],
        row["error_code"],
    ) == (
        "resolved",
        "success",
        "success",
        None,
    )
    assert row["branch"] == s.branch and row["pr_number"] == 100
    # The branch exists with the approved change, built on the broken PR's commit
    assert remote.branches() == {"main", "chaos/run-abc", s.branch}
    assert remote.show(s.branch, MAIN) == "import sys"
    assert git(remote.path, "rev-parse", f"{s.branch}~1") == remote.head_sha
    assert row["fix_sha"] == git(remote.path, "rev-parse", s.branch)
    # Main and the PR's own branch were not touched
    assert git(remote.path, "rev-parse", "main") == remote.main_sha
    assert git(remote.path, "rev-parse", "chaos/run-abc") == remote.head_sha
    [pull] = s.hub.opened
    assert (pull["head"], pull["base"]) == (s.branch, "chaos/run-abc")
    assert s.diff_hash in pull["body"] and "bob" in pull["body"]


def test_every_step_is_audited(build: Callable[..., Scene], database_url: str) -> None:
    s = build()
    s.approve()
    done = [a for a in actions(database_url) if a.startswith("execution.")]
    assert done == [
        "execution.started",
        "execution.cloned",
        "execution.diff_applied",
        "execution.pushed",
        "execution.pr_opened",
        "execution.verified",
        "execution.merging",
        "execution.merged",
        "execution.resolved",
    ]
    who = rows(
        database_url,
        "SELECT DISTINCT actor FROM audit_log WHERE action LIKE 'execution.%'",
    )
    assert [r["actor"] for r in who] == ["executor"]


def test_the_incident_shows_its_execution(build: Callable[..., Scene]) -> None:
    s = build()
    s.approve()
    body = s.client.get(f"/incidents/{s.incident}").json()
    assert body["status"] == "resolved"
    assert (
        body["execution"]["pr_number"] == 100
        and body["execution"]["ci_state"] == "success"
    )


def test_ci_is_watched_until_it_is_final(build: Callable[..., Scene]) -> None:
    s = build()
    s.hub.ci = ["pending", "pending", "success"]
    s.approve()
    assert s.hub.ci_calls == 3 and s.status() == "resolved"


def test_failing_ci_is_stored_and_the_pr_stays(build: Callable[..., Scene]) -> None:
    s = build()
    s.hub.ci = ["pending", "failure"]
    s.approve()
    row = s.execution()
    assert (s.status(), row["ci_state"], row["error_code"]) == (
        "failed",
        "failure",
        "ci_failed",
    )
    assert row["pr_number"] == 100  # the PR is still there for a human to read


def test_ci_that_never_ends_leaves_the_pr_open_not_failed(
    build: Callable[..., Scene],
) -> None:
    s = build()
    s.hub.ci = ["pending"]
    s.executor.ci_timeout_seconds = 0
    s.approve()
    assert (s.status(), s.execution()["ci_state"]) == ("fix_pr_opened", "timeout")


def test_ci_that_cannot_be_read_is_unavailable(build: Callable[..., Scene]) -> None:
    s = build()
    s.hub.ci_error = True
    s.approve()
    assert (s.status(), s.execution()["ci_state"]) == ("fix_pr_opened", "unavailable")


# ---- running twice


def test_running_twice_opens_one_pr(build: Callable[..., Scene]) -> None:
    s = build()
    s.approve()
    assert s.approve().status_code == 200  # a repeat approval triggers it again
    s.executor(s.incident)
    s.executor(s.incident)
    assert len(s.hub.opened) == 1 and len(rows(s.url, "SELECT 1 FROM executions")) == 1
    assert "execution.skipped" in actions(s.url)
    assert s.status() == "resolved"


def test_two_runs_at_once_open_one_pr(build: Callable[..., Scene]) -> None:
    from concurrent.futures import ThreadPoolExecutor

    s = build(auto=False)
    s.approve()
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(s.executor, [s.incident] * 4))
    assert len(s.hub.opened) == 1 and s.status() == "resolved"


def test_a_pr_found_on_github_is_adopted_not_duplicated(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    s.hub.ci_error = True  # the run stops at the open PR, before any merge
    s.executor(s.incident)
    s.hub.ci_error = False
    # Lose our record, as if the process died after opening the PR
    with connect(s.url) as connection:
        connection.execute("DELETE FROM executions")
    s.executor(s.incident)
    assert len(s.hub.opened) == 1 and s.status() == "resolved"


def test_a_failed_run_that_opened_no_pr_is_retried_by_approving_again(
    build: Callable[..., Scene],
) -> None:
    s = build(TOML_FIX)
    s.lock.fail = True
    s.approve()
    assert s.status() == "failed" and s.execution()["error_code"] == "lock_failed"
    assert s.hub.opened == [] and s.remote.branches() == {"main", "chaos/run-abc"}
    s.lock.fail = False
    assert s.approve().status_code == 200
    assert s.status() == "resolved" and len(s.hub.opened) == 1


def test_a_failed_run_with_a_pr_is_not_retried(build: Callable[..., Scene]) -> None:
    s = build()
    s.hub.ci = ["failure"]
    s.approve()
    s.approve()
    assert len(s.hub.opened) == 1 and s.status() == "failed"


# ---- refusing


def test_nothing_runs_without_an_approval(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    s.executor(s.incident)
    assert rows(s.url, "SELECT 1 FROM executions") == [] and s.hub.opened == []
    assert "execution.refused" in actions(s.url)
    assert s.remote.branches() == {"main", "chaos/run-abc"}


def test_a_rejected_proposal_is_never_executed(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    s.client.post(
        f"/incidents/{s.incident}/reject", json={"reason": "no"}, headers=s.bob
    )
    s.executor(s.incident)
    assert rows(s.url, "SELECT 1 FROM executions") == []


def test_a_diff_changed_after_approval_is_not_applied(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    evil = FIX.replace("import sys", "import evil")
    with connect(s.url) as connection:
        connection.execute(
            "UPDATE proposals SET proposal = jsonb_set(proposal, '{fix_diff}', to_jsonb(%s::text))",
            (evil,),
        )
    s.executor(s.incident)
    assert s.status() == "failed" and "hash" in s.execution()["error_code"]
    assert s.remote.branches() == {"main", "chaos/run-abc"} and s.hub.opened == []


def test_a_changed_stored_hash_is_not_trusted_either(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    with connect(s.url) as connection:
        connection.execute("UPDATE approvals SET proposal_hash = %s", ("0" * 64,))
    s.executor(s.incident)
    assert s.status() == "failed" and "hash" in s.execution()["error_code"]


def test_an_approval_by_another_role_is_not_trusted(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    with connect(s.url) as connection:
        connection.execute("UPDATE approvals SET approver_role = 'admin'")
    s.executor(s.incident)
    assert s.status() == "failed" and "role" in s.execution()["error_code"]


def test_an_old_approval_has_expired(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    s.approve()
    with connect(s.url) as connection:
        connection.execute(
            "UPDATE approvals SET created_at = now() - interval '2 hours'"
        )
    s.executor(s.incident)
    assert s.execution()["error_code"] == "approval_expired" and s.hub.opened == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"pr_head": "e" * 40}, "pr_changed"),
        ({"pr_state": "closed"}, "pr_not_open"),
        ({"pr_repo": "someone/else"}, "pr_not_in_repo"),
    ],
)
def test_a_pr_that_is_no_longer_the_approved_one_is_left_alone(
    build: Callable[..., Scene], change: dict[str, str], code: str
) -> None:
    s = build(auto=False)
    s.approve()
    for name, value in change.items():
        setattr(s.hub, name, value)
    s.executor(s.incident)
    assert s.execution()["error_code"] == code
    assert s.remote.branches() == {"main", "chaos/run-abc"} and s.hub.opened == []


def test_a_diff_that_does_not_apply_fails_without_pushing(
    build: Callable[..., Scene],
) -> None:
    s = build(FIX.replace("-import os", "-import nothing"))
    s.approve()
    assert s.execution()["error_code"] == "git_apply_failed"
    assert s.remote.branches() == {"main", "chaos/run-abc"}


def test_the_workflows_folder_is_never_touched(build: Callable[..., Scene]) -> None:
    s = build(WORKFLOW_FIX)
    s.approve()
    assert s.execution()["error_code"] == "forbidden_path"
    assert s.remote.branches() == {"main", "chaos/run-abc"} and s.hub.opened == []


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        ".github/a/uv.lock",
        ".git/config",
        "../x",
        "/etc/passwd",
        "a/../../b",
        "services/catalog/uv.lock",
        "package-lock.json",
    ],
)
def test_forbidden_paths(path: str) -> None:
    assert forbidden(path)


@pytest.mark.parametrize("path", [MAIN, "services/orders/pyproject.toml", "README.md"])
def test_allowed_paths(path: str) -> None:
    assert not forbidden(path)


def test_the_final_guard_still_blocks_github_with_a_lockfile_name() -> None:
    assert forbidden(".github/uv.lock", lockfiles=False)
    assert not forbidden("services/catalog/uv.lock", lockfiles=False)


# ---- lockfiles (D28)


def test_a_changed_manifest_gets_its_lockfile_in_the_commit(
    build: Callable[..., Scene],
) -> None:
    s = build(TOML_FIX)
    s.approve()
    assert s.status() == "resolved"
    assert s.lock.calls == [("catalog", "pyproject.toml")]
    assert s.remote.files(s.branch) >= {TOML, "services/catalog/uv.lock"}
    assert s.remote.show(s.branch, "services/catalog/uv.lock") == "locked"
    # The approved hash covers the diff only, and says so in the audit log
    assert "execution.lockfiles_made" in actions(s.url)


def test_no_manifest_means_no_lock_tool(build: Callable[..., Scene]) -> None:
    s = build()
    s.approve()
    assert s.lock.calls == []


def test_a_tool_that_writes_other_files_is_stopped(build: Callable[..., Scene]) -> None:
    s = build(TOML_FIX)
    s.lock.extra = "surprise.txt"
    s.approve()
    assert s.execution()["error_code"] == "unexpected_files"
    assert s.remote.branches() == {"main", "chaos/run-abc"}


# ---- only fix branches, only the executor's own words


def test_a_branch_other_than_a_fix_branch_cannot_be_pushed(
    remote: Remote, tmp_path: Path
) -> None:
    hub = FakeHub(remote)
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    for branch in ("main", "master", "fix/incident-x", "fix/../main", "chaos/run-abc"):
        with pytest.raises(Stop, match="bad_branch"):
            Executor._push(hub, repo, branch)


def test_failures_keep_a_code_not_the_error_text(
    build: Callable[..., Scene], remote: Remote
) -> None:
    s = build(auto=False)
    s.approve()
    # A remote that does not exist: git's own message names the path
    s.hub.remote_url = "/does/not/exist/" + "secret-looking-name"
    s.executor(s.incident)
    code = s.execution()["error_code"]
    assert code == "git_fetch_failed"
    dump = str(rows(s.url, "SELECT * FROM audit_log")) + str(
        rows(s.url, "SELECT * FROM executions")
    )
    assert "secret-looking-name" not in dump


def test_nothing_in_the_pr_text_comes_from_the_model(
    build: Callable[..., Scene],
) -> None:
    s = build()
    s.approve()
    [pull] = s.hub.opened
    assert "because proposed" not in pull["title"] + pull["body"]  # the agent's reason


def test_the_executor_never_raises(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    s.approve()

    def broken() -> Any:
        raise RuntimeError("no github")

    s.executor._hub = broken
    s.executor(s.incident)  # does not raise
    assert s.status() == "failed" and s.execution()["error_code"] == "RuntimeError"


# ---- a restart in the middle of a run (D39)


def restart(s: Scene) -> Executor:
    """What a new process has: new executor, same database and same GitHub."""
    return Executor(
        s.url,
        lambda: s.hub,
        timedelta(minutes=30),
        lock=s.lock,
        poll_seconds=0,
        ci_timeout_seconds=5,
        sleep=lambda x: None,
    )


def run_api(s: Scene, executor: Executor) -> TestClient:
    """A new API process: its worker starts with it and looks for unfinished work."""
    app = create_app(
        s.url,
        Agent(),
        execute=lambda incident: None,
        resumer=executor,
        resume_interval_seconds=0.05,
    )
    return TestClient(app)


def wait_for(s: Scene, status: str, seconds: float = 10) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if s.status() == status:
            return
        time.sleep(0.05)
    raise AssertionError(f"status stayed {s.status()!r}, wanted {status!r}")


def test_the_api_stops_while_ci_runs_and_the_next_start_reaches_resolved(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    s.hub.die_in = "ci_state"
    with pytest.raises(Died):
        s.executor(s.incident)
    # The old process is gone: the PR is open and nothing says how CI ended
    row = s.execution()
    assert (row["status"], row["ci_state"], s.status()) == (
        "fix_pr_opened",
        "pending",
        "fix_pr_opened",
    )
    last = max(r["id"] for r in rows(s.url, "SELECT id FROM audit_log"))

    s.hub.die_in = None
    s.hub.ci = ["pending", "pending", "success"]
    with run_api(s, restart(s)):
        wait_for(s, "resolved")

    assert s.execution()["ci_state"] == "success"
    assert len(s.hub.opened) == 1  # carried on, did not open a second PR
    later = [
        r["action"]
        for r in rows(s.url, "SELECT id, action FROM audit_log ORDER BY id")
        if r["id"] > last
    ]
    assert later == [
        "execution.resumed",
        "execution.verified",
        "execution.merging",
        "execution.merged",
        "execution.resolved",
    ]
    # The live stream shows it too: it reads the same state and audit rows
    state, entries = read_changes(s.url, s.incident, last)
    assert state and state["status"] == "resolved"
    assert [e["action"] for e in entries][-1] == "execution.resolved"


def test_a_run_that_died_before_opening_the_pr_is_finished(
    build: Callable[..., Scene], remote: Remote
) -> None:
    s = build(auto=False)
    s.approve()
    s.hub.die_in = "open_pull"
    with pytest.raises(Died):
        s.executor(s.incident)
    assert s.execution()["status"] == "executing" and not s.hub.opened
    pushed = git(remote.path, "rev-parse", s.branch)

    s.hub.die_in = None
    with run_api(s, restart(s)):
        wait_for(s, "resolved")

    # Same commit as before (deterministic), one PR
    assert git(remote.path, "rev-parse", s.branch) == pushed
    assert len(s.hub.opened) == 1 and s.execution()["pr_number"] == 100


def test_a_held_lock_keeps_a_second_worker_away(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    s.approve()
    s.hub.die_in = "ci_state"
    with pytest.raises(Died):
        s.executor(s.incident)
    s.hub.die_in = None
    other = restart(s)
    with s.executor._held(s.incident) as mine:
        assert mine
        other.resume(s.incident)
        # Nothing was asked of GitHub and nothing was written
        assert s.hub.ci_calls == 0 and s.status() == "fix_pr_opened"
        assert "execution.resumed" not in actions(s.url)
    other.resume(s.incident)
    assert s.status() == "resolved"


def test_two_workers_at_once_watch_ci_once(build: Callable[..., Scene]) -> None:
    from concurrent.futures import ThreadPoolExecutor

    s = build(auto=False)
    s.approve()
    s.hub.die_in = "ci_state"
    with pytest.raises(Died):
        s.executor(s.incident)
    s.hub.die_in = None
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(restart(s).resume, [s.incident] * 4))
    assert s.status() == "resolved"
    assert actions(s.url).count("execution.verified") == 1
    assert actions(s.url).count("execution.merged") == 1 and len(s.hub.merge_calls) == 1
    assert actions(s.url).count("execution.resumed") == 1


def test_only_interrupted_executions_are_listed(build: Callable[..., Scene]) -> None:
    s = build()
    s.approve()
    assert s.status() == "resolved" and s.executor.unfinished() == []
    with connect(s.url) as connection:
        connection.execute(
            "UPDATE executions SET status = 'fix_pr_opened', ci_state = 'timeout'"
        )
    # A CI that already timed out is not watched again for ever
    assert s.executor.unfinished() == []
    with connect(s.url) as connection:
        connection.execute("UPDATE executions SET ci_state = 'pending'")
    assert s.executor.unfinished() == [s.incident]


def test_a_resumed_run_whose_approval_expired_fails_with_a_code(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    s.hub.die_in = "open_pull"
    with pytest.raises(Died):
        s.executor(s.incident)
    with connect(s.url) as connection:
        connection.execute(
            "UPDATE approvals SET created_at = now() - interval '2 hours'"
        )
    restart(s).resume(s.incident)
    assert (s.status(), s.execution()["error_code"]) == ("failed", "approval_expired")
    assert not s.hub.opened


def test_the_worker_starts_one_watch_per_incident() -> None:
    from uuid import uuid4

    release, seen = threading.Event(), []
    one = uuid4()

    def handle(incident_id: UUID) -> None:
        seen.append(incident_id)
        release.wait(5)

    worker = ResumeWorker(lambda: [one], handle, interval_seconds=60)
    worker.tick()
    worker.tick()  # the first watch is still going: no second one
    time.sleep(0.2)
    assert seen == [one]
    release.set()
    worker.join_children()
    worker.tick()
    worker.join_children()
    assert seen == [one, one]


def test_the_worker_survives_a_failing_lookup() -> None:
    def broken() -> list[UUID]:
        raise RuntimeError("database down")

    ResumeWorker(broken, lambda i: None).tick()


# ---- the merge and the result (D40)


def test_a_green_fix_is_merged_into_the_broken_prs_branch_and_resolved(
    build: Callable[..., Scene],
) -> None:
    s = build()
    s.hub.target_ci = ["pending", "pending", "success"]
    s.approve()
    row = s.execution()
    # Exactly the commit we pushed, as the number of the fix PR: never main
    assert s.hub.merge_calls == [(100, row["fix_sha"])]
    assert s.hub.opened[0]["base"] == "chaos/run-abc"
    assert (row["status"], row["merge_sha"], row["target_ci_state"]) == (
        "resolved",
        "c" * 40,
        "success",
    )
    assert s.status() == "resolved" and s.hub.target_calls == 3


def test_red_ci_after_the_merge_is_failed_after_merge_and_nothing_is_undone(
    build: Callable[..., Scene],
) -> None:
    s = build()
    s.hub.target_ci = ["pending", "failure"]
    s.approve()
    row = s.execution()
    assert (row["status"], row["target_ci_state"], row["error_code"]) == (
        "failed_after_merge",
        "failure",
        "ci_failed_after_merge",
    )
    assert s.status() == "failed_after_merge"
    # No revert, no second merge, no push after it
    assert len(s.hub.merge_calls) == 1
    assert "execution.failed_after_merge" in actions(s.url)
    assert s.executor.unfinished() == []


def test_a_fix_whose_ci_is_red_is_not_merged(build: Callable[..., Scene]) -> None:
    s = build()
    s.hub.ci = ["failure"]
    s.approve()
    assert s.hub.merge_calls == [] and s.status() == "failed"


def test_a_target_ci_that_never_ends_stays_merging_and_is_not_watched_again(
    build: Callable[..., Scene],
) -> None:
    s = build()
    s.executor.ci_timeout_seconds = 0
    s.hub.target_ci = ["pending"]
    s.approve()
    row = s.execution()
    # The fix PR's CI had a result at once, so only the second watch timed out
    assert (row["status"], row["target_ci_state"]) == ("merging", "timeout")
    assert s.executor.unfinished() == []


def interrupt(s: Scene, where: str) -> None:
    """Run until the process 'dies' at `where`."""
    s.approve()
    s.hub.die_in = where
    with pytest.raises(Died):
        s.executor(s.incident)
    s.hub.die_in = None


def test_a_restart_before_the_merge_merges_once(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    interrupt(s, "merge_pull")
    assert (s.execution()["status"], s.execution()["merge_sha"]) == ("merging", None)
    restart(s).resume(s.incident)
    assert s.status() == "resolved" and s.execution()["merge_sha"] == "c" * 40
    assert len(s.hub.merge_calls) == 2  # the one that died, and the real one


def test_a_merge_that_happened_but_was_not_written_down_is_adopted(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    interrupt(s, "after_merge")
    assert s.hub.merged and s.execution()["merge_sha"] is None
    restart(s).resume(s.incident)
    # Not merged a second time: GitHub already says it is merged
    assert len(s.hub.merge_calls) == 1
    assert (s.status(), s.execution()["merge_sha"]) == ("resolved", "c" * 40)


def test_a_restart_while_the_merged_branchs_ci_runs_only_watches(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    interrupt(s, "target_ci")
    assert (s.execution()["status"], s.execution()["target_ci_state"]) == (
        "merging",
        "pending",
    )
    s.hub.target_ci = ["pending", "success"]
    with run_api(s, restart(s)):
        wait_for(s, "resolved")
    assert len(s.hub.merge_calls) == 1


def test_resuming_after_the_pr_is_open_needs_no_fresh_approval(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    interrupt(s, "ci_state")
    with connect(s.url) as connection:
        connection.execute(
            "UPDATE approvals SET created_at = now() - interval '5 hours'"
        )
    restart(s).resume(s.incident)
    assert s.status() == "resolved" and len(s.hub.merge_calls) == 1


def test_an_old_approval_still_cannot_start_an_execution(
    build: Callable[..., Scene],
) -> None:
    s = build(auto=False)
    s.approve()
    with connect(s.url) as connection:
        connection.execute(
            "UPDATE approvals SET created_at = now() - interval '5 hours'"
        )
    s.executor(s.incident)
    assert (s.status(), s.execution()["error_code"]) == ("failed", "approval_expired")
    assert s.hub.opened == [] and s.hub.merge_calls == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda h: setattr(h, "fix_head", "d" * 40), "merge_fix_changed"),
        (lambda h: setattr(h, "pr_head", "e" * 40), "merge_pr_changed"),
        (lambda h: setattr(h, "pr_state", "closed"), "merge_pr_not_open"),
        (lambda h: setattr(h, "pr_repo", "someone/else"), "merge_pr_not_open"),
        (lambda h: setattr(h, "broken_ref", "other-branch"), "merge_wrong_base"),
        (lambda h: setattr(h, "default", "chaos/run-abc"), "merge_base_is_default"),
        (lambda h: setattr(h, "broken_ref", "main"), "merge_wrong_base"),
    ],
)
def test_the_merge_checks_before_it_merges(
    build: Callable[..., Scene], change: Callable[[FakeHub], None], code: str
) -> None:
    s = build(auto=False)
    interrupt(s, "merge_pull")
    calls = len(s.hub.merge_calls)
    change(s.hub)
    restart(s).resume(s.incident)
    assert (s.status(), s.execution()["error_code"]) == ("failed", code)
    assert len(s.hub.merge_calls) == calls and not s.hub.merged


def test_a_base_that_is_main_is_never_merged_into(build: Callable[..., Scene]) -> None:
    s = build(auto=False)
    interrupt(s, "merge_pull")
    # The fix PR somehow targets main, and so does the broken PR's branch
    s.hub.opened[0]["base"] = "main"
    s.hub.broken_ref = "main"
    restart(s).resume(s.incident)
    assert (s.status(), s.execution()["error_code"]) == (
        "failed",
        "merge_base_is_default",
    )
    assert not s.hub.merged


@pytest.mark.parametrize("status", [405, 409, 422])
def test_a_merge_github_refuses_fails_with_its_status(
    build: Callable[..., Scene], status: int
) -> None:
    s = build()
    s.hub.merge_error = status
    s.approve()
    assert (s.status(), s.execution()["error_code"]) == (
        "failed",
        f"merge_refused_{status}",
    )
    assert not s.hub.merged


def test_the_merge_is_audited_step_by_step(build: Callable[..., Scene]) -> None:
    s = build()
    s.approve()
    rows_ = rows(
        s.url,
        "SELECT action, details FROM audit_log WHERE action IN"
        " ('execution.merging', 'execution.merged', 'execution.resolved') ORDER BY id",
    )
    assert [r["action"] for r in rows_] == [
        "execution.merging",
        "execution.merged",
        "execution.resolved",
    ]
    assert rows_[1]["details"]["merge_sha"] == "c" * 40


def test_the_stream_sees_the_new_statuses(build: Callable[..., Scene]) -> None:
    s = build()
    s.approve()
    state, entries = read_changes(s.url, s.incident, 0)
    assert state and state["status"] == "resolved"
    assert state["execution"]["merge_sha"] == "c" * 40
    assert "execution.merged" in [e["action"] for e in entries]


# ---- memory is written once, and only when resolved (D41)


@pytest.fixture
def scene_with_memory(
    build: Callable[..., Any],
) -> Callable[..., tuple[Any, FakeMemories]]:
    def go(**options: Any) -> tuple[Any, FakeMemories]:
        memories = FakeMemories()
        return build(memories=lambda: memories, **options), memories

    return go


def test_a_resolved_incident_is_remembered_once_with_our_own_text(
    scene_with_memory: Callable[..., tuple[Any, FakeMemories]], database_url: str
) -> None:
    s, memories = scene_with_memory()
    s.approve()
    assert s.status() == "resolved"
    [(text, meta)] = memories.added
    assert meta == {
        "incident_id": str(s.incident),
        "runbook_id": "RB-003",
        "service": "catalog",
        "approver": "bob",
        "pr_number": 8,
    }
    for fact in (
        "F401 unused import",
        "runbook: RB-003",
        "approved by: bob",
        f"incident: {s.incident}",
    ):
        assert fact in text
    assert SECRET not in text
    assert "memory.written" in actions(database_url)
    # Writing again (a restart right after the status changed) does not duplicate it
    with connect(database_url) as connection:
        approved = load_approved(connection, s.incident, timedelta(minutes=30))
    assert approved is not None
    s.executor._remember(approved)
    assert len(memories.added) == 1 and "memory.skipped" in actions(database_url)


@pytest.mark.parametrize(
    "setup",
    [
        lambda s: setattr(s.hub, "ci", ["failure"]),
        lambda s: setattr(s.hub, "target_ci", ["failure"]),
        lambda s: setattr(s.hub, "merge_error", 405),
    ],
)
def test_nothing_is_remembered_unless_the_incident_is_resolved(
    scene_with_memory: Callable[..., tuple[Any, FakeMemories]],
    setup: Callable[[Any], None],
) -> None:
    s, memories = scene_with_memory()
    setup(s)
    s.approve()
    assert s.status() != "resolved" and memories.added == []


def test_a_timed_out_target_ci_is_not_remembered(
    scene_with_memory: Callable[..., tuple[Any, FakeMemories]],
) -> None:
    s, memories = scene_with_memory()
    s.executor.ci_timeout_seconds = 0
    s.hub.target_ci = ["pending"]
    s.approve()
    assert s.status() == "merging" and memories.added == []


def test_memory_that_is_down_does_not_undo_the_resolution(
    scene_with_memory: Callable[..., tuple[Any, FakeMemories]], database_url: str
) -> None:
    s, memories = scene_with_memory()
    memories.down = True
    s.approve()
    assert s.status() == "resolved"
    [failed] = rows(
        database_url,
        "SELECT details FROM audit_log WHERE action = 'memory.write_failed'",
    )
    assert failed["details"] == {"code": "MemoryUnavailable"}


def test_an_incident_without_a_failure_signature_is_not_remembered(
    scene_with_memory: Callable[..., tuple[Any, FakeMemories]], database_url: str
) -> None:
    s, memories = scene_with_memory(signature=None)
    s.approve()
    assert s.status() == "resolved" and memories.added == []
    assert "memory.skipped" in actions(database_url)


def test_without_a_memory_the_executor_works_as_before(
    build: Callable[..., Any],
) -> None:
    s = build()
    s.approve()
    assert s.status() == "resolved"
