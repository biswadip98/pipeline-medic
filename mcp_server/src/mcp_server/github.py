"""Read from GitHub. There is one method, and it can only GET."""

import subprocess
from typing import Protocol

from mcp_server.access import require_repo
from mcp_server.errors import ToolFailure

TIMEOUT_SECONDS = 60


class GitHubReader(Protocol):
    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        """GET repos/<repo>/<path> and return the body."""
        ...


class GhCli:
    """Uses the logged-in `gh`. Its token can write, so only GET is ever sent."""

    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        command = ["gh", "api", "--method", "GET", "--hostname", "github.com"]
        if raw:
            # Job logs contain colour codes, which gh refuses to print by default
            command.append("--allow-escape-sequences")
        command.append(f"repos/{require_repo(repo)}/{path}")
        try:
            result = subprocess.run(
                command, check=False, capture_output=True, timeout=TIMEOUT_SECONDS
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ToolFailure(f"could not run gh: {type(error).__name__}") from error
        if result.returncode != 0:
            # gh's own message is left out: it is not needed and not redacted
            raise ToolFailure(f"GitHub request failed: {path}")
        return result.stdout.decode("utf-8", errors="replace")
