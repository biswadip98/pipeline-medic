"""The executor: after an approval, the application (never the model) applies the
approved diff, pushes a `fix/*` branch, opens a PR and watches its CI (D32). When
that CI is green it merges the fix PR into the broken PR's branch and watches the
result (D40).

It trusts nothing it is handed. Before it touches anything it checks again that
the approval is by an approver, for this exact diff, for this commit, and still
fresh. The diff, the PR and the repository are untrusted text and are only ever
treated as data. Failures are stored as short codes, never as the text of an
error, because that text could hold output from git, a log or a model.
"""

import hashlib
import hmac
import logging
import os
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

import psycopg
from agent.memory.model import Memories
from agent.memory.text import memory_text, service_of
from agent.propose import load_settings

from backend import store
from backend.db import connect
from backend.github_app import FULL_NAME, AppConfig, GitHubApp, GitHubError

logger = logging.getLogger(__name__)

ACTOR = "executor"
# First half of the advisory-lock key; the second half is the incident id's hash
LOCK_CLASS = 7426
# Only this shape can be pushed: a fixed prefix and the incident's UUID
BRANCH = re.compile(r"^fix/incident-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
# Lockfiles are made by the tool, never by the model (D28)
LOCKFILES = {"uv.lock", "package-lock.json"}
LOCK_COMMANDS = {
    "pyproject.toml": ["uv", "--no-config", "lock"],
    # No install scripts: package.json is untrusted
    "package.json": ["npm", "install", "--package-lock-only", "--ignore-scripts"],
}
LOCK_FILE_FOR = {"pyproject.toml": "uv.lock", "package.json": "package-lock.json"}
IDENTITY = ("PipelineMedic", "pipeline-medic@users.noreply.github.com")
COMMAND_TIMEOUT = 300
DEFAULT_CI_TIMEOUT = 20 * 60
DEFAULT_POLL = 30.0
# Consecutive failed questions to GitHub before CI is called "unavailable"
MAX_CI_ERRORS = 5


class Hub(Protocol):
    """What the executor needs from GitHub. `GitHubApp` is the real one."""

    remote_url: str

    def git_env(self) -> dict[str, str]: ...
    def pull_request(self, number: int) -> dict[str, Any]: ...
    def find_open_pull(self, branch: str) -> dict[str, Any] | None: ...
    def open_pull(
        self, head: str, base: str, title: str, body: str
    ) -> dict[str, Any]: ...
    def ci_state(self, sha: str) -> str: ...
    def default_branch(self) -> str: ...
    def merge_pull(self, number: int, expected_head_sha: str) -> str: ...


# Directory and manifest name in; the lockfile next to it is rewritten
LockFn = Callable[[Path, str], None]


class Stop(Exception):
    """The execution cannot go on. Only `code` is kept (see the module note)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def tool_environment(config_dir: Path) -> dict[str, str]:
    """An environment for uv and npm with no credentials in it.

    npm refuses to start if its user and global config are the same file, so each
    gets its own empty file (pointing both at /dev/null stopped every npm run).
    """
    user, system = config_dir / "user.npmrc", config_dir / "global.npmrc"
    user.touch()
    system.touch()
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        # The user's npm login must not reach a registry the repo names
        "NPM_CONFIG_USERCONFIG": str(user),
        "NPM_CONFIG_GLOBALCONFIG": str(system),
    }


def run_lock(directory: Path, manifest: str) -> None:
    """Make the lockfile with uv or npm, with no credentials in the environment."""
    try:
        with tempfile.TemporaryDirectory() as config:
            done = subprocess.run(
                LOCK_COMMANDS[manifest],
                cwd=directory,
                env=tool_environment(Path(config)),
                capture_output=True,
                timeout=COMMAND_TIMEOUT,
                check=False,
            )
    except (OSError, subprocess.TimeoutExpired):
        raise Stop("lock_failed") from None
    if done.returncode != 0:
        raise Stop("lock_failed")


def forbidden(path: str, *, lockfiles: bool = True) -> bool:
    """Paths the executor never writes: workflows, git internals, escapes.

    A lockfile is forbidden in the approved diff (D28) but is what the executor
    itself adds afterwards, so the final check passes `lockfiles=False`.
    """
    parts = Path(path).parts
    return (
        path.startswith("/")
        or ".." in parts
        or ".git" in parts
        or parts[:1] == (".github",)
        or (lockfiles and Path(path).name in LOCKFILES)
    )


def changed_paths(repo: Path) -> set[str]:
    done = _git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    entries = [e for e in done.split("\0") if e]
    # Without --index a rename shows as a delete plus an add, so one path per entry
    return {e[3:] for e in entries}


def _git(
    repo: Path, *args: str, env: dict[str, str] | None = None, stdin: str | None = None
) -> str:
    """Run git in a clean environment. Raises Stop; the error text is dropped."""
    base = {
        "PATH": os.environ.get("PATH", ""),
        # No user config, no hooks, no questions asked
        "HOME": str(repo.parent),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    try:
        done = subprocess.run(
            ["git", "-c", f"core.hooksPath={os.devnull}", *args],
            cwd=repo,
            env={**base, **(env or {})},
            input=stdin,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise Stop(f"git_{args[0]}_failed") from None
    if done.returncode != 0:
        raise Stop(f"git_{args[0]}_failed")
    return done.stdout


@dataclass
class Approved:
    """Everything the executor needs, read once from the database."""

    incident_id: UUID
    proposal_id: UUID
    pr_number: int
    head_sha: str
    diff: str
    diff_hash: str
    approver: str
    approved_at: Any
    expired: bool
    problems: list[str] = field(default_factory=list)


def load_approved(
    connection: psycopg.Connection, incident_id: UUID, ttl: timedelta
) -> Approved | None:
    """The incident's approval joined to its proposal, with every check redone."""
    row = connection.execute(
        "SELECT p.id AS proposal_id, p.head_sha, p.proposal, p.diff_sha256, p.status,"
        " a.proposal_hash, a.head_sha AS approved_sha, a.approver_role, a.created_at,"
        " u.name AS approver, i.pr_number, (now() - a.created_at) > %s AS expired"
        " FROM approvals a JOIN proposals p ON p.id = a.proposal_id"
        " JOIN incidents i ON i.id = a.incident_id"
        " JOIN users u ON u.id = a.approver_id"
        " WHERE a.incident_id = %s AND a.decision = 'approved'",
        (ttl, incident_id),
    ).fetchone()
    if row is None:
        return None
    diff = (row["proposal"] or {}).get("fix_diff") or ""
    # Both hashes, and a fresh one from the diff itself, so a row edited behind
    # our back does not pass (the same rule as the approval, D31)
    fresh = store.diff_hash(row["proposal"]) or ""
    problems = []
    if row["approver_role"] != "approver":
        problems.append("role")
    if not (
        fresh
        and hmac.compare_digest(fresh, row["proposal_hash"])
        and hmac.compare_digest(fresh, row["diff_sha256"] or "")
    ):
        problems.append("hash")
    if row["status"] != "approved" or row["approved_sha"] != row["head_sha"]:
        problems.append("state")
    if not SHA.match(row["head_sha"]):
        problems.append("sha")
    return Approved(
        incident_id,
        row["proposal_id"],
        row["pr_number"],
        row["head_sha"],
        diff,
        fresh,
        row["approver"],
        row["created_at"],
        row["expired"],
        problems,
    )


def unfinished_ids(connection: psycopg.Connection) -> list[UUID]:
    found = connection.execute(
        "SELECT incident_id FROM executions WHERE status = 'executing'"
        " OR (status = 'fix_pr_opened' AND ci_state = 'pending')"
        " OR status = 'verified'"
        " OR (status = 'merging' AND (merge_sha IS NULL OR target_ci_state = 'pending'))"
        " ORDER BY created_at, id"
    ).fetchall()
    return [row["incident_id"] for row in found]


class Executor:
    """Call it with an incident id. It never raises: a failure is recorded."""

    def __init__(
        self,
        url: str,
        hub: Callable[[], Hub],
        ttl: timedelta,
        *,
        lock: LockFn = run_lock,
        poll_seconds: float = DEFAULT_POLL,
        ci_timeout_seconds: float = DEFAULT_CI_TIMEOUT,
        sleep: Callable[[float], None] = time.sleep,
        memories: Callable[[], Memories] | None = None,
    ) -> None:
        self._memories = memories
        self.url = url
        self._hub = hub
        self.ttl = ttl
        self.lock = lock
        self.poll_seconds = poll_seconds
        self.ci_timeout_seconds = ci_timeout_seconds
        self.sleep = sleep

    def __call__(self, incident_id: UUID) -> None:
        try:
            claimed = self._claim(incident_id)
            if claimed is None:
                return
            execution_id, approved = claimed
            with self._held(incident_id) as got:
                # False: the resume worker took it a moment ago, and it will finish it
                if got:
                    self._guarded(
                        execution_id,
                        incident_id,
                        lambda: self._run(execution_id, approved),
                    )
        except Exception as error:  # noqa: BLE001 - the background task must not crash
            logger.error(
                "execution of incident %s broke: %s", incident_id, type(error).__name__
            )

    def _guarded(
        self, execution_id: UUID, incident_id: UUID, work: Callable[[], None]
    ) -> None:
        """Run the work; whatever goes wrong is recorded as a short code."""
        try:
            work()
        except Stop as stop:
            self._fail(execution_id, incident_id, stop.code)
        except GitHubError as error:
            self._fail(execution_id, incident_id, f"github: {error.code}"[:80])
        except Exception as error:  # noqa: BLE001 - recorded, never raised
            self._fail(execution_id, incident_id, type(error).__name__)

    # -- one worker per execution (D39) -------------------------------------------

    @contextmanager
    def _held(self, incident_id: UUID) -> Iterator[bool]:
        """A Postgres advisory lock on this incident, held while its connection lives.

        The lock belongs to the connection, so if this process dies the database
        drops it by itself and another worker can take over: no lease to expire.
        """
        connection = psycopg.connect(self.url, autocommit=True)
        try:
            row = connection.execute(
                "SELECT pg_try_advisory_lock(%s::int, hashtext(%s))",
                (LOCK_CLASS, str(incident_id)),
            ).fetchone()
            yield bool(row and row[0])
        finally:
            connection.close()

    def unfinished(self) -> list[UUID]:
        """Incidents whose execution was interrupted: starting, or watching CI.

        A CI that already ended as `timeout` or `unavailable` is not listed: it
        would be watched again for ever.
        """
        with connect(self.url) as connection:
            return unfinished_ids(connection)

    def resume(self, incident_id: UUID) -> None:
        """Carry on an interrupted execution. Never raises. Safe to call twice."""
        try:
            with self._held(incident_id) as got:
                if got:
                    self._resume_locked(incident_id)
        except Exception as error:  # noqa: BLE001 - the worker must not crash
            logger.error(
                "resuming incident %s broke: %s", incident_id, type(error).__name__
            )

    def _resume_locked(self, incident_id: UUID) -> None:
        with connect(self.url) as connection:
            # Looked at again under the lock: the owner may have finished meanwhile
            row = connection.execute(
                "SELECT id, status FROM executions WHERE incident_id = %s",
                (incident_id,),
            ).fetchone()
            if row is None or incident_id not in unfinished_ids(connection):
                return
            store.audit(
                connection,
                "execution.resumed",
                incident_id,
                actor=ACTOR,
                status=row["status"],
            )
            approved = load_approved(connection, incident_id, self.ttl)
        execution_id = row["id"]
        if approved is None:
            self._fail(execution_id, incident_id, "not_approved")
            return
        if row["status"] == "executing":
            # Starting is what the approval's time limit is for (D40): the same steps as
            # a first run. An opened PR is adopted, a pushed branch is the same commit
            self._guarded(
                execution_id, incident_id, lambda: self._run(execution_id, approved)
            )
            return
        # The PR exists: what is left (watch CI, merge, watch again) needs no new approval
        try:
            hub = self._hub()
        except Exception:  # noqa: BLE001 - GitHub not set up now; try next time
            return
        self._guarded(
            execution_id, incident_id, lambda: self._finish(hub, execution_id, approved)
        )

    # -- the claim: at most one execution per incident --------------------------

    def _claim(self, incident_id: UUID) -> tuple[UUID, Approved] | None:
        with connect(self.url) as connection:
            approved = load_approved(connection, incident_id, self.ttl)
            if approved is None:
                store.audit(
                    connection,
                    "execution.refused",
                    incident_id,
                    actor=ACTOR,
                    code="not_approved",
                )
                return None
            branch = f"fix/incident-{incident_id}"
            row = connection.execute(
                "INSERT INTO executions (incident_id, proposal_id, status, branch)"
                " VALUES (%s, %s, 'executing', %s) ON CONFLICT (incident_id) DO NOTHING"
                " RETURNING id",
                (incident_id, approved.proposal_id, branch),
            ).fetchone()
            if row is None:
                row = self._reclaim(connection, incident_id)
            if row is None:
                store.audit(
                    connection,
                    "execution.skipped",
                    incident_id,
                    actor=ACTOR,
                    code="already_running_or_done",
                )
                return None
            self._set_incident(connection, incident_id, "executing", "")
            store.audit(
                connection,
                "execution.started",
                incident_id,
                actor=ACTOR,
                branch=branch,
                approver=approved.approver,
                proposal_hash=approved.diff_hash,
            )
            return row["id"], approved

    @staticmethod
    def _reclaim(
        connection: psycopg.Connection, incident_id: UUID
    ) -> dict[str, Any] | None:
        """A failed execution that opened no PR may be tried again (by approving again)."""
        return connection.execute(
            "UPDATE executions SET status = 'executing', error_code = NULL, updated_at = now()"
            " WHERE incident_id = %s AND status = 'failed' AND pr_number IS NULL RETURNING id",
            (incident_id,),
        ).fetchone()

    # -- bookkeeping -------------------------------------------------------------

    @staticmethod
    def _set_incident(
        connection: psycopg.Connection, incident_id: UUID, status: str, reason: str
    ) -> None:
        connection.execute(
            "UPDATE incidents SET status = %s, reason = CASE WHEN %s = '' THEN reason ELSE %s END,"
            " updated_at = now() WHERE id = %s",
            (status, reason, reason, incident_id),
        )

    def _step(self, incident_id: UUID, action: str, **details: Any) -> None:
        with connect(self.url) as connection:
            store.audit(connection, action, incident_id, actor=ACTOR, **details)

    def _update(
        self,
        execution_id: UUID,
        incident_id: UUID,
        status: str,
        action: str,
        **columns: Any,
    ) -> None:
        """Move the execution and its incident on, and audit it, in one transaction."""
        names = ", ".join(f"{name} = %s" for name in columns)
        with connect(self.url) as connection:
            connection.execute(
                f"UPDATE executions SET status = %s, updated_at = now(){', ' + names if names else ''}"
                " WHERE id = %s",
                (status, *columns.values(), execution_id),
            )
            self._set_incident(
                connection, incident_id, status, columns.get("error_code") or ""
            )
            audited = {k: v for k, v in columns.items() if k != "pr_url"}
            store.audit(connection, action, incident_id, actor=ACTOR, **audited)

    def _fail(self, execution_id: UUID, incident_id: UUID, code: str) -> None:
        logger.error("execution of incident %s failed: %s", incident_id, code)
        self._update(
            execution_id, incident_id, "failed", "execution.failed", error_code=code
        )

    # -- the work ----------------------------------------------------------------

    def _run(self, execution_id: UUID, approved: Approved) -> None:
        incident = approved.incident_id
        branch = f"fix/incident-{incident}"
        if not BRANCH.match(branch):
            raise Stop("bad_branch")
        if approved.problems:
            raise Stop("approval_invalid:" + ",".join(approved.problems))
        hub = self._hub()
        live = hub.pull_request(approved.pr_number)
        self._check_pull(live, approved)
        existing = hub.find_open_pull(branch)
        if existing is not None:
            # A earlier run got as far as opening the PR, then stopped
            fix_sha = hub.pull_request(existing["number"])["head_sha"]
            self._opened(execution_id, incident, existing, fix_sha)
        else:
            # The time limit is for starting: nothing is pushed on an old approval (D40)
            if approved.expired:
                raise Stop("approval_expired")
            fix_sha = self._build_and_push(hub, approved, branch)
            pull = hub.open_pull(branch, live["head_ref"], *self._text(approved))
            self._opened(execution_id, incident, pull, fix_sha)
        self._finish(hub, execution_id, approved)

    @staticmethod
    def _check_pull(live: dict[str, Any], approved: Approved) -> None:
        """The PR must still be the one approved: open, in shoplite, at the same commit."""
        if live["head_repo"] != FULL_NAME:
            raise Stop("pr_not_in_repo")
        if live["state"] != "open":
            raise Stop("pr_not_open")
        if not hmac.compare_digest(live["head_sha"], approved.head_sha):
            raise Stop("pr_changed")

    @staticmethod
    def _text(approved: Approved) -> tuple[str, str]:
        """PR title and body. Only values we made ourselves, no model or log text."""
        title = f"PipelineMedic: proposed fix for PR #{approved.pr_number}"
        body = (
            f"Proposed fix for the failing CI of PR #{approved.pr_number}.\n\n"
            f"- Incident: `{approved.incident_id}`\n"
            f"- Approved by: {approved.approver}\n"
            f"- Approved diff sha256: `{approved.diff_hash}`\n\n"
            "Opened by the PipelineMedic application after a human approved this "
            "exact diff. If its CI is green the application merges it into the "
            "broken PR's branch, never into the default branch."
        )
        return title, body

    def _build_and_push(self, hub: Hub, approved: Approved, branch: str) -> str:
        incident = approved.incident_id
        with tempfile.TemporaryDirectory(prefix="medic-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            self._clone(hub, repo, approved)
            self._step(incident, "execution.cloned", head_sha=approved.head_sha)
            files = self._apply(repo, approved, Path(tmp) / "fix.diff")
            self._step(incident, "execution.diff_applied", files=sorted(files))
            locked = self._lockfiles(repo, files)
            if locked:
                self._step(incident, "execution.lockfiles_made", files=sorted(locked))
            fix_sha = self._commit(repo, approved, branch, files | locked)
            self._push(hub, repo, branch)
            self._step(incident, "execution.pushed", branch=branch, fix_sha=fix_sha)
            return fix_sha

    @staticmethod
    def _clone(hub: Hub, repo: Path, approved: Approved) -> None:
        _git(repo, "init", "-q")
        _git(repo, "remote", "add", "origin", hub.remote_url)
        _git(
            repo,
            "fetch",
            "-q",
            "--depth",
            "1",
            "origin",
            approved.head_sha,
            env=hub.git_env(),
        )
        _git(repo, "checkout", "-q", "--detach", "FETCH_HEAD")
        if _git(repo, "rev-parse", "HEAD").strip() != approved.head_sha:
            raise Stop("wrong_commit")

    @staticmethod
    def _apply(repo: Path, approved: Approved, patch: Path) -> set[str]:
        # The hash is checked again here, on the text about to be applied
        digest = hashlib.sha256(approved.diff.encode()).hexdigest()
        if not hmac.compare_digest(digest, approved.diff_hash):
            raise Stop("diff_hash_mismatch")
        patch.write_text(
            approved.diff if approved.diff.endswith("\n") else approved.diff + "\n"
        )
        _git(repo, "apply", "--whitespace=nowarn", str(patch))
        files = changed_paths(repo)
        if not files:
            raise Stop("empty_change")
        if any(forbidden(f) for f in files):
            raise Stop("forbidden_path")
        return files

    def _lockfiles(self, repo: Path, files: set[str]) -> set[str]:
        """Make lockfiles for changed manifests. They are not part of the approved hash."""
        made: set[str] = set()
        for path in sorted(files):
            manifest = Path(path).name
            if manifest in LOCK_FILE_FOR:
                self.lock((repo / path).parent, manifest)
                made.add(str(Path(path).parent / LOCK_FILE_FOR[manifest]))
        # Whatever the tools wrote must be a lockfile we expected, nothing else
        extra = changed_paths(repo) - files - made
        if extra:
            raise Stop("unexpected_files")
        return {m for m in made if (repo / m).exists()}

    @staticmethod
    def _commit(repo: Path, approved: Approved, branch: str, files: set[str]) -> str:
        if not BRANCH.match(branch):
            raise Stop("bad_branch")
        _git(repo, "checkout", "-q", "-b", branch)
        _git(repo, "add", "--", *sorted(files))
        staged = {
            p
            for p in _git(repo, "diff", "--cached", "--name-only", "-z").split("\0")
            if p
        }
        # Lockfiles are fine here; workflows and git internals never are
        if not staged or any(forbidden(p, lockfiles=False) for p in staged):
            raise Stop("forbidden_path")
        # Same author and time every run, so a retry makes the same commit
        when = str(int(approved.approved_at.timestamp()))
        env = {
            "GIT_AUTHOR_NAME": IDENTITY[0],
            "GIT_AUTHOR_EMAIL": IDENTITY[1],
            "GIT_COMMITTER_NAME": IDENTITY[0],
            "GIT_COMMITTER_EMAIL": IDENTITY[1],
            "GIT_AUTHOR_DATE": f"{when} +0000",
            "GIT_COMMITTER_DATE": f"{when} +0000",
        }
        message = f"fix: apply approved proposal {approved.diff_hash[:12]} for PR #{approved.pr_number}"
        _git(repo, "commit", "-q", "-m", message, env=env)
        return _git(repo, "rev-parse", "HEAD").strip()

    @staticmethod
    def _push(hub: Hub, repo: Path, branch: str) -> None:
        # The last gate: the only thing that can ever be pushed is fix/incident-<uuid>
        if not BRANCH.match(branch) or branch in ("main", "master"):
            raise Stop("bad_branch")
        refspec = f"refs/heads/{branch}:refs/heads/{branch}"
        _git(repo, "push", "-q", "origin", refspec, env=hub.git_env())

    def _opened(
        self, execution_id: UUID, incident: UUID, pull: dict[str, Any], fix_sha: str
    ) -> None:
        self._update(
            execution_id,
            incident,
            "fix_pr_opened",
            "execution.pr_opened",
            pr_number=pull["number"],
            pr_url=pull["url"],
            fix_sha=fix_sha,
            ci_state="pending",
        )

    def _row(self, execution_id: UUID) -> dict[str, Any]:
        with connect(self.url) as connection:
            row = connection.execute(
                "SELECT status, pr_number, fix_sha, ci_state, merge_sha, target_ci_state"
                " FROM executions WHERE id = %s",
                (execution_id,),
            ).fetchone()
        assert row is not None
        return row

    def _finish(self, hub: Hub, execution_id: UUID, approved: Approved) -> None:
        """From wherever the run is: watch the fix PR's CI, merge it, watch the result."""
        incident = approved.incident_id
        row = self._row(execution_id)
        if row["status"] == "fix_pr_opened":
            if row["ci_state"] != "pending":
                return
            self._watch(hub, execution_id, incident, row["fix_sha"])
            row = self._row(execution_id)
        if row["status"] in ("verified", "merging"):
            self._merge(hub, execution_id, approved, row)

    def _poll(self, hub: Hub, sha: str) -> str:
        """Ask for the CI result until it is final: success, failure, timeout or unavailable."""
        deadline = time.monotonic() + self.ci_timeout_seconds
        errors = 0
        while True:
            try:
                state = hub.ci_state(sha)
                errors = 0
            except GitHubError:
                state, errors = "pending", errors + 1
                if errors >= MAX_CI_ERRORS:
                    return "unavailable"
            if state in ("success", "failure"):
                return state
            if time.monotonic() >= deadline:
                return "timeout"
            self.sleep(self.poll_seconds)

    def _watch(
        self, hub: Hub, execution_id: UUID, incident: UUID, fix_sha: str
    ) -> None:
        """The fix PR's CI."""
        outcome = self._poll(hub, fix_sha)
        if outcome == "success":
            self._update(
                execution_id,
                incident,
                "verified",
                "execution.verified",
                ci_state="success",
            )
        elif outcome == "failure":
            self._update(
                execution_id,
                incident,
                "failed",
                "execution.failed",
                ci_state="failure",
                error_code="ci_failed",
            )
        else:
            self._ci_unresolved(execution_id, incident, outcome)

    def _ci_unresolved(self, execution_id: UUID, incident: UUID, state: str) -> None:
        # The PR is open and may still go green: not "failed", not "verified"
        self._update(
            execution_id,
            incident,
            "fix_pr_opened",
            "execution.ci_unresolved",
            ci_state=state,
        )

    # -- the merge (D40) -----------------------------------------------------------

    def _merge(
        self, hub: Hub, execution_id: UUID, approved: Approved, row: dict[str, Any]
    ) -> None:
        """Merge the green fix PR into the broken PR's branch, then watch that branch's CI."""
        incident = approved.incident_id
        if row["status"] != "merging":
            self._update(execution_id, incident, "merging", "execution.merging")
        merge_sha = row["merge_sha"]
        if merge_sha is None:
            merge_sha = self._do_merge(hub, approved, row["pr_number"], row["fix_sha"])
            self._update(
                execution_id,
                incident,
                "merging",
                "execution.merged",
                merge_sha=merge_sha,
                target_ci_state="pending",
            )
        elif row["target_ci_state"] != "pending":
            return
        outcome = self._poll(hub, merge_sha)
        if outcome == "success":
            self._update(
                execution_id,
                incident,
                "resolved",
                "execution.resolved",
                target_ci_state="success",
            )
            # The only moment anything is written to memory (D41)
            self._remember(approved)
        elif outcome == "failure":
            # Never reverted by the app: a person decides what to do with the branch
            self._update(
                execution_id,
                incident,
                "failed_after_merge",
                "execution.failed_after_merge",
                target_ci_state="failure",
                error_code="ci_failed_after_merge",
            )
        else:
            self._update(
                execution_id,
                incident,
                "merging",
                "execution.target_ci_unresolved",
                target_ci_state=outcome,
            )

    def _remember(self, approved: Approved) -> None:
        """Keep the resolved incident in memory. Never raises, never changes the status."""
        if self._memories is None:
            return
        incident = approved.incident_id
        try:
            self._write_memory(approved)
        except Exception as error:  # noqa: BLE001 - memory is optional
            code = type(error).__name__
            logger.error("memory write for incident %s failed: %s", incident, code)
            try:
                self._step(incident, "memory.write_failed", code=code)
            except Exception:  # noqa: BLE001, S110 - the database is the problem; nothing more to do
                pass

    def _write_memory(self, approved: Approved) -> None:
        incident = approved.incident_id
        with connect(self.url) as connection:
            row = connection.execute(
                "SELECT runbook_id, signature, proposal FROM proposals WHERE id = %s",
                (approved.proposal_id,),
            ).fetchone()
            resolved = connection.execute(
                "SELECT 1 FROM incidents WHERE id = %s AND status = 'resolved'",
                (incident,),
            ).fetchone()
        assert row is not None and self._memories is not None
        # Checked here too, not only by the caller (rule 6): only an approved fix
        # whose CI is green may become a memory
        if resolved is None or approved.problems:
            self._step(incident, "memory.skipped", code="not_resolved")
            return
        # Without the failure's signature a memory could never be found again
        if not (row["signature"] or "").strip():
            self._step(incident, "memory.skipped", code="no_signature")
            return
        memories = self._memories()
        if memories.find_incident(str(incident)) is not None:
            self._step(incident, "memory.skipped", code="already_written")
            return
        files = [str(f) for f in (row["proposal"] or {}).get("files_changed") or []]
        text = memory_text(
            incident_id=str(incident),
            signature=row["signature"],
            runbook_id=row["runbook_id"],
            files=files,
            diff=approved.diff,
            approver=approved.approver,
        )
        meta = {
            "incident_id": str(incident),
            "runbook_id": row["runbook_id"],
            "service": service_of(files),
            "approver": approved.approver,
            "pr_number": approved.pr_number,
        }
        memory_id = memories.add(text, {k: v for k, v in meta.items() if v is not None})
        self._step(incident, "memory.written", memory_id=memory_id)

    def _do_merge(
        self, hub: Hub, approved: Approved, fix_number: int, fix_sha: str
    ) -> str:
        """The checks, then the merge. Returns the broken PR's new head commit."""
        if approved.problems:
            raise Stop("approval_invalid:" + ",".join(approved.problems))
        fix = hub.pull_request(fix_number)
        if fix.get("merged"):
            # An earlier run merged and stopped before writing it down
            return self._merged_sha(fix)
        broken = hub.pull_request(approved.pr_number)
        self._check_merge(hub, fix, broken, approved, fix_sha)
        try:
            return hub.merge_pull(fix_number, fix_sha)
        except GitHubError as error:
            # An answer that never arrived may still have been a merge
            again = hub.pull_request(fix_number)
            if again.get("merged"):
                return self._merged_sha(again)
            raise Stop(f"merge_refused_{error.status or 0}") from None

    @staticmethod
    def _merged_sha(fix: dict[str, Any]) -> str:
        sha = fix.get("merge_commit_sha")
        if not isinstance(sha, str) or not SHA.match(sha):
            raise Stop("merge_sha_unknown")
        return sha

    @staticmethod
    def _check_merge(
        hub: Hub,
        fix: dict[str, Any],
        broken: dict[str, Any],
        approved: Approved,
        fix_sha: str,
    ) -> None:
        """Merge only the commit we pushed, into only the branch we were approved for."""
        if fix["head_repo"] != FULL_NAME or fix["state"] != "open":
            raise Stop("merge_fix_pr_not_open")
        if not hmac.compare_digest(fix["head_sha"], fix_sha):
            raise Stop("merge_fix_changed")
        if broken["state"] != "open" or broken["head_repo"] != FULL_NAME:
            raise Stop("merge_pr_not_open")
        if not hmac.compare_digest(broken["head_sha"], approved.head_sha):
            raise Stop("merge_pr_changed")
        base = fix["base_ref"]
        if base != broken["head_ref"]:
            raise Stop("merge_wrong_base")
        # Never into the default branch: changes reach it only by a person merging the PR
        if base in ("main", "master") or base == hub.default_branch():
            raise Stop("merge_base_is_default")


def real_hub() -> Hub:
    """GitHub through the App. Raises GitHubError if it is not set up."""
    return GitHubApp(AppConfig.from_settings(load_settings()))
