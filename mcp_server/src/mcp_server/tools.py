"""The three tools. Files come through the allowlist, GitHub through GitHubReader."""

import base64
import binascii
import json
import re
import subprocess
from typing import Any
from urllib.parse import quote

from mcp_server.access import SHOPLITE_REPO, AccessDenied, Allowlist, require_repo
from mcp_server.errors import ToolFailure
from mcp_server.github import GitHubReader
from mcp_server.logs import failing_part

FAILED = {"failure", "timed_out", "startup_failure"}
MAX_JOBS = 3
MAX_FILE_PAGES = 3
MAX_FILE_BYTES = 200_000


class Tools:
    def __init__(self, allowlist: Allowlist, github: GitHubReader) -> None:
        self.allowlist = allowlist
        self.github = github

    def _json(self, path: str) -> Any:
        return json.loads(self.github.get(require_repo(SHOPLITE_REPO), path))

    def _head_sha(self, pr_number: int) -> str:
        head = self._json(f"pulls/{pr_number}")["head"]
        # A fork's code and logs are written by a stranger, in another repository
        require_repo((head.get("repo") or {}).get("full_name", ""))
        return head["sha"]

    def get_pr_head_commit(self, pr_number: int) -> str:
        """The newest commit of the PR, as a full 40-character SHA."""
        sha = self._head_sha(pr_number)
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ToolFailure(f"GitHub gave no commit for PR #{pr_number}")
        return sha

    def get_failed_run_logs(self, pr_number: int) -> str:
        sha = self._head_sha(pr_number)
        runs = self._json(
            f"actions/runs?head_sha={sha}&event=pull_request&per_page=100"
        )["workflow_runs"]
        latest = {}
        for run in sorted(runs, key=lambda r: r["run_number"]):
            latest[run["workflow_id"]] = run
        jobs = [
            job
            for run in latest.values()
            if run["conclusion"] in FAILED
            for job in self._json(f"actions/runs/{int(run['id'])}/jobs?per_page=100")[
                "jobs"
            ]
            if job["conclusion"] in FAILED
        ]
        if not jobs:
            return f"No failed CI job found for PR #{pr_number}."
        parts = [self._job_log(job) for job in jobs[:MAX_JOBS]]
        if len(jobs) > MAX_JOBS:
            parts.append(f"({len(jobs) - MAX_JOBS} more failed jobs not shown)")
        return "\n\n".join(parts)

    def _job_log(self, job: dict[str, Any]) -> str:
        steps = [s["name"] for s in job["steps"] if s["conclusion"] in FAILED]
        log = self.github.get(
            require_repo(SHOPLITE_REPO),
            f"actions/jobs/{int(job['id'])}/logs",
            raw=True,
        )
        failed = ", ".join(steps) or "unknown"
        return f"=== job: {job['name']} | failed step: {failed}\n{failing_part(log)}"

    def get_pr_changed_files(self, pr_number: int) -> str:
        self._head_sha(pr_number)
        lines: list[str] = []
        for page in range(1, MAX_FILE_PAGES + 1):
            files = self._json(f"pulls/{pr_number}/files?per_page=100&page={page}")
            lines += [f"{f['status']}: {f['filename']}" for f in files]
            if len(files) < 100:
                break
        else:
            lines.append("(list cut off: there may be more files)")
        return "\n".join(lines) or "No files changed."

    def read_file(self, path: str, pr_number: int | None = None) -> str:
        """Read one committed file: from a PR, or else from the local clone."""
        if pr_number is not None:
            return self._read_pr_file(path, pr_number)
        root = self.allowlist.shoplite
        # Messages repeat only what was asked: local folder names stay private
        refused = AccessDenied(f"not an allowed shoplite file: {path}")
        try:
            real = self.allowlist.resolve(root / path)
        except AccessDenied:
            raise refused from None
        if not real.is_relative_to(root):
            raise refused
        # Only committed files: untracked ones (.env, node_modules) stay private
        tracked = subprocess.run(
            ["git", "-C", str(root), "--literal-pathspecs", "ls-files"]
            + ["--error-unmatch", "--", str(real.relative_to(root))],
            check=False,
            capture_output=True,
        )
        if tracked.returncode != 0 or not real.is_file():
            raise ToolFailure(f"not a committed shoplite file: {path}")
        if real.stat().st_size > MAX_FILE_BYTES:
            raise ToolFailure(f"file is too large: {path}")
        try:
            text = self.allowlist.read_text(real)
        except UnicodeDecodeError as error:
            raise ToolFailure(f"not a text file: {path}") from error
        return text

    def _read_pr_file(self, path: str, pr_number: int) -> str:
        """The file as it is in the PR's newest commit, read from GitHub."""
        parts = path.split("/")
        # The path becomes part of a URL, so it must not be able to change it
        if any(part in ("", ".", "..") or part.lower() == ".git" for part in parts):
            raise AccessDenied(f"not an allowed shoplite file: {path}")
        sha = self._head_sha(pr_number)
        url = "/".join(quote(part, safe="") for part in parts)
        entry = self._json(f"contents/{url}?ref={quote(sha, safe='')}")
        # A folder comes back as a list; links and submodules have another type
        if not isinstance(entry, dict) or entry.get("type") != "file":
            raise ToolFailure(f"not a file in PR #{pr_number}: {path}")
        if entry["size"] > MAX_FILE_BYTES:
            raise ToolFailure(f"file is too large: {path}")
        try:
            return base64.b64decode(entry["content"]).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as error:
            raise ToolFailure(f"not a text file: {path}") from error
