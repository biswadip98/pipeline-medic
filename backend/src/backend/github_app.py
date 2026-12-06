"""GitHub as the application, not as a person (D32).

The App's private key signs a 9 minute JWT; GitHub trades it for an installation
token that lives one hour and is limited to the one repository below. The key and
the token are never logged, printed or put in an error message. The client can
only talk to `OWNER/REPO`: the repository is a constant, not a parameter.
"""

import base64
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import jwt

OWNER = "biswadip98"
REPO = "shoplite"
FULL_NAME = f"{OWNER}/{REPO}"
API = "https://api.github.com"
# The least the executor needs. Asking for exactly these also caps the token
PERMISSIONS = {"contents": "write", "pull_requests": "write", "actions": "read"}
# Renew a little early so a call never starts with a token about to die
REFRESH_BEFORE_SECONDS = 300
FAILING = {"failure", "cancelled", "timed_out", "action_required", "startup_failure"}
PASSING = {"success", "neutral", "skipped"}


class GitHubError(Exception):
    """A GitHub call failed. Carries the status and a short code, never a body."""

    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class AppConfig:
    app_id: str
    installation_id: str
    key_path: Path

    @classmethod
    def from_settings(cls, settings: dict[str, str | None]) -> "AppConfig":
        names = (
            "GITHUB_APP_ID",
            "GITHUB_APP_INSTALLATION_ID",
            "GITHUB_APP_PRIVATE_KEY_PATH",
        )
        missing = [n for n in names if not settings.get(n)]
        if missing:
            raise GitHubError(f"missing settings: {', '.join(missing)}")
        return cls(
            str(settings["GITHUB_APP_ID"]),
            str(settings["GITHUB_APP_INSTALLATION_ID"]),
            Path(str(settings["GITHUB_APP_PRIVATE_KEY_PATH"])).expanduser(),
        )


@dataclass
class Token:
    value: str = field(repr=False)  # repr=False: a stray print must not show it
    expires_at: float
    permissions: dict[str, str]
    repositories: list[str]

    def fresh(self) -> bool:
        return time.time() < self.expires_at - REFRESH_BEFORE_SECONDS


def app_jwt(config: AppConfig, now: float | None = None) -> str:
    """A signed proof that we are the App. Valid 9 minutes (GitHub's limit is 10)."""
    issued = int(now if now is not None else time.time())
    try:
        key = config.key_path.read_text()
    except OSError:
        raise GitHubError("private key unreadable") from None
    payload = {"iat": issued - 60, "exp": issued + 540, "iss": config.app_id}
    try:
        return jwt.encode(payload, key, algorithm="RS256")
    except (ValueError, TypeError, jwt.PyJWTError):
        raise GitHubError("private key invalid") from None


def _parse_expiry(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


class GitHubApp:
    """Mints installation tokens and makes calls on the one repository."""

    def __init__(
        self,
        config: AppConfig,
        client: httpx.Client | None = None,
        *,
        permissions: dict[str, str] | None = None,
    ) -> None:
        self._config = config
        self._client = client or httpx.Client(base_url=API, timeout=20)
        self._permissions = PERMISSIONS if permissions is None else permissions
        self._token: Token | None = None

    # -- tokens --------------------------------------------------------------

    def token(self) -> Token:
        if self._token is None or not self._token.fresh():
            self._token = self._mint()
        return self._token

    def _mint(self) -> Token:
        body: dict[str, Any] = {"repositories": [REPO]}
        if self._permissions:
            body["permissions"] = self._permissions
        reply = self._send(
            "POST",
            f"/app/installations/{self._config.installation_id}/access_tokens",
            headers={"Authorization": f"Bearer {app_jwt(self._config)}"},
            json=body,
        )
        data = reply.json()
        repositories = [r["name"] for r in data.get("repositories") or []]
        # Refuse a token that reaches more than the one repository we asked for
        if repositories != [REPO]:
            raise GitHubError("token is not limited to the one repository")
        return Token(
            data["token"],
            _parse_expiry(data["expires_at"]),
            data.get("permissions", {}),
            repositories,
        )

    # -- calls ---------------------------------------------------------------

    def _send(self, method: str, path: str, **options: Any) -> httpx.Response:
        try:
            reply = self._client.request(method, path, **options)
        except httpx.HTTPError as error:
            raise GitHubError(f"network error ({type(error).__name__})") from None
        if reply.status_code >= 400:
            # Status only: a body could echo what we sent
            raise GitHubError(f"github answered {reply.status_code}", reply.status_code)
        return reply

    def call(self, method: str, path: str, **options: Any) -> Any:
        """A call on this repository: `path` is relative to /repos/OWNER/REPO."""
        headers = {
            "Authorization": f"Bearer {self.token().value}",
            "Accept": "application/vnd.github+json",
        }
        reply = self._send(
            method, f"/repos/{FULL_NAME}{path}", headers=headers, **options
        )
        return reply.json() if reply.content else None

    def git_env(self) -> dict[str, str]:
        """Environment for `git push`, so the token is not in a command line or URL."""
        basic = base64.b64encode(
            f"x-access-token:{self.token().value}".encode()
        ).decode()
        return {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
        }

    remote_url = f"https://github.com/{FULL_NAME}.git"

    # -- what the executor needs ---------------------------------------------

    def pull_request(self, number: int) -> dict[str, Any]:
        data = self.call("GET", f"/pulls/{number}")
        head = data["head"]
        return {
            "state": data["state"],
            "head_ref": head["ref"],
            "head_sha": head["sha"],
            "head_repo": (head.get("repo") or {}).get("full_name"),
            "base_ref": data["base"]["ref"],
            "merged": bool(data.get("merged")),
            "merge_commit_sha": data.get("merge_commit_sha"),
        }

    def default_branch(self) -> str:
        return str(self.call("GET", "")["default_branch"])

    def merge_pull(self, number: int, expected_head_sha: str) -> str:
        """Squash-merge a PR, only if its head is still `expected_head_sha`.

        GitHub itself enforces the `sha` (409 if the head moved), so a commit
        pushed between our check and this call cannot slip in. Returns the
        commit the base branch now points to.
        """
        data = self.call(
            "PUT",
            f"/pulls/{number}/merge",
            json={
                "merge_method": "squash",
                "sha": expected_head_sha,
                "commit_title": f"PipelineMedic: merge approved fix (#{number})",
            },
        )
        if not data or data.get("merged") is not True or not data.get("sha"):
            raise GitHubError("merge was not done")
        return str(data["sha"])

    def find_open_pull(self, branch: str) -> dict[str, Any] | None:
        found = self.call(
            "GET", "/pulls", params={"state": "open", "head": f"{OWNER}:{branch}"}
        )
        return (
            {"number": found[0]["number"], "url": found[0]["html_url"]}
            if found
            else None
        )

    def open_pull(self, head: str, base: str, title: str, body: str) -> dict[str, Any]:
        data = self.call(
            "POST",
            "/pulls",
            json={"head": head, "base": base, "title": title, "body": body},
        )
        return {"number": data["number"], "url": data["html_url"]}

    def ci_state(self, sha: str) -> str:
        """pending, success or failure, from the workflow runs on a commit."""
        data = self.call(
            "GET", "/actions/runs", params={"head_sha": sha, "per_page": 100}
        )
        runs = data.get("workflow_runs", [])
        if not runs:
            return "pending"
        if any(r["status"] == "completed" and r["conclusion"] in FAILING for r in runs):
            return "failure"
        if all(r["status"] == "completed" and r["conclusion"] in PASSING for r in runs):
            return "success"
        return "pending"
