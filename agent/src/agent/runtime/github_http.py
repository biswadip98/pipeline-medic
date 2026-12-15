"""Read GitHub with a short-lived read-only token the backend gave us (D59).

Only GET exists here. The token can read contents, actions and pull requests and
nothing else (the backend asks GitHub for exactly that), and it is never put in an
error message or sent to any host but api.github.com.
"""

from urllib.parse import urlsplit

import httpx
from mcp_server.access import require_repo
from mcp_server.errors import ToolFailure

from agent.runtime.egress import LOG_SUFFIXES

API = "https://api.github.com"
TIMEOUT_SECONDS = 30
MAX_BYTES = 20_000_000


class HttpGitHub:
    def __init__(
        self, token: str, transport: httpx.BaseTransport | None = None
    ) -> None:
        # A stray newline would end up in an HTTP header
        if not (token.isascii() and token.isprintable() and " " not in token):
            raise ToolFailure("GitHub token has invalid characters")
        self._token = token
        self._transport = transport

    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        url = f"{API}/repos/{require_repo(repo)}/{path}"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            with httpx.Client(
                transport=self._transport, timeout=TIMEOUT_SECONDS
            ) as client:
                reply = client.get(url, headers=headers)
                if raw and reply.status_code == 302:
                    reply = client.get(self._log_link(reply.headers.get("location")))
        except httpx.HTTPError as error:
            raise ToolFailure(f"GitHub request failed: {path}") from error
        if reply.status_code != 200 or len(reply.content) > MAX_BYTES:
            # Status only: the body is not needed and is not redacted
            raise ToolFailure(f"GitHub request failed: {path}")
        return reply.content.decode("utf-8", errors="replace")

    @staticmethod
    def _log_link(location: str | None) -> str:
        """Where a job log is, and only if GitHub's own storage is the host."""
        parts = urlsplit(location or "")
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not host.endswith(LOG_SUFFIXES):
            raise ToolFailure("GitHub sent the log somewhere not allowed")
        return str(location)
