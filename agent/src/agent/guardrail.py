"""Checks in code that a proposed fix must pass. A prompt cannot talk past these."""

import os
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from mcp_server.redact import MASK, redact

from agent.proposal import Proposal

MAX_DIFF_LINES = 50
TIMEOUT_SECONDS = 30
_HEADERS = ("diff --git ", "--- ", "+++ ", "rename ", "copy ")

# Returns a file as it is in the PR, or None if it cannot be read
ReadFile = Callable[[str], str | None]


def _git(folder: Path, *arguments: str, diff: str = "") -> tuple[bool, str]:
    # Without GIT_* variables and personal settings, git can only see the folder
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    result = subprocess.run(
        ["git", *arguments],
        cwd=folder,
        env=env,
        input=diff.encode(),
        capture_output=True,
        check=False,
        timeout=TIMEOUT_SECONDS,
    )
    return result.returncode == 0, result.stdout.decode(errors="replace")


def _allowed(path: str) -> bool:
    parts = path.split("/")
    return (
        len(parts) > 1
        and parts[0] == "services"
        and not any(p in ("", ".", "..") for p in parts)
        and not any(p.lower() in (".git", ".github") for p in parts)
    )


def _touched(folder: Path, diff: str) -> tuple[list[str], str]:
    """Ask git which files the diff changes. Returns (paths, problem)."""
    ok, numbers = _git(folder, "apply", "--numstat", "-z", diff=diff)
    ok_summary, summary = _git(folder, "apply", "--summary", diff=diff)
    rows = [row.split("\t", 2) for row in numbers.split("\0") if row]
    if not (ok and ok_summary and rows):
        return [], "not a diff that git can read"
    # The summary is empty when a diff only edits the content of existing files
    if summary.strip():
        return [], "diff may only edit files, not add, delete, rename or chmod them"
    if any(added == "-" for added, _, _ in rows):
        return [], "binary changes are not allowed"
    return [path for _, _, path in rows], ""


def _check_files(proposal: Proposal, read: ReadFile) -> list[str]:
    diff = proposal.fix_diff
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        # Its own repository: inside another one, git apply may skip files
        if not _git(folder, "init", "--quiet")[0]:
            return ["could not prepare a temporary copy"]
        paths, problem = _touched(folder, diff)
        if problem:
            return [problem]
        named = [line for line in diff.splitlines() if line.startswith(_HEADERS)]
        if any(".github/" in line.lower() for line in named):
            return ["diff must never touch .github/"]
        outside = [p for p in paths + proposal.files_changed if not _allowed(p)]
        if outside:
            return [f"only files inside services/ may change: {sorted(set(outside))}"]
        if set(paths) != set(proposal.files_changed):
            return ["files_changed does not match the files in the diff"]
        for path in set(paths):
            text = read(path)
            if text is None:
                return [f"cannot read the PR's version of {path}"]
            copy = folder / path
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(text.encode())
        if not _git(folder, "apply", "--check", diff=diff)[0]:
            return ["diff does not apply cleanly to the PR's code"]
    return []


def check(proposal: Proposal, runbook_id: str, read: ReadFile) -> list[str]:
    """Why the fix is refused. An empty list means it passed."""
    failures = []
    if proposal.runbook_id != runbook_id:
        failures.append(f"runbook must be {runbook_id}, not {proposal.runbook_id}")
    if len(proposal.fix_diff.splitlines()) > MAX_DIFF_LINES:
        failures.append(f"diff is longer than {MAX_DIFF_LINES} lines")
    # The copy is built from redacted text, so such a diff would not fit the code
    if MASK in proposal.fix_diff or redact(proposal.fix_diff) != proposal.fix_diff:
        failures.append("diff contains a secret or a redacted value")
    # Do not hand a diff that already failed to git
    return failures or _check_files(proposal, read)
