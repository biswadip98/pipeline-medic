"""Ask GitHub who a person is (D38).

The API never believes the dashboard about identity. The dashboard hands over the
GitHub access token it got, and this module asks GitHub itself: first "was this
token issued to OUR OAuth app?" (so a token a different app got from the same
person cannot be replayed here), then "whose is it?". Tokens are not logged, not
stored and not put in an error message.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx

API = "https://api.github.com"
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


class GitHubUnavailable(Exception):
    """GitHub could not be asked (network, rate limit, missing settings)."""


@dataclass(frozen=True)
class GitHubIdentity:
    id: int
    login: str


# Returns None when GitHub says the token is not valid for this app
Verifier = Callable[[str], GitHubIdentity | None]
LoginLookup = Callable[[str], GitHubIdentity | None]


def _identity(data: object) -> GitHubIdentity:
    if not isinstance(data, dict) or not isinstance(data.get("id"), int):
        raise GitHubUnavailable("unexpected answer")
    login = data.get("login")
    if not isinstance(login, str) or not LOGIN.fullmatch(login):
        raise GitHubUnavailable("unexpected answer")
    return GitHubIdentity(data["id"], login)


def _get(client: httpx.Client, path: str, **kwargs: object) -> httpx.Response:
    try:
        return client.get(f"{API}{path}", **kwargs)  # type: ignore[arg-type]
    except httpx.HTTPError as error:
        raise GitHubUnavailable(type(error).__name__) from None


def real_verifier(client_id: str | None, client_secret: str | None) -> Verifier:
    def verify(access_token: str) -> GitHubIdentity | None:
        # Not configured means no sign-in, never "sign in without the check"
        if not client_id or not client_secret:
            raise GitHubUnavailable("GITHUB_OAUTH_CLIENT_ID/SECRET are not set")
        with httpx.Client(timeout=10, headers=HEADERS) as client:
            try:
                owned = client.post(
                    f"{API}/applications/{client_id}/token",
                    auth=(client_id, client_secret),
                    json={"access_token": access_token},
                )
            except httpx.HTTPError as error:
                raise GitHubUnavailable(type(error).__name__) from None
            if owned.status_code in (404, 422):
                return None
            if owned.status_code != 200:
                raise GitHubUnavailable(f"status {owned.status_code}")
            user = _get(
                client, "/user", headers={"Authorization": f"Bearer {access_token}"}
            )
            if user.status_code == 401:
                return None
            if user.status_code != 200:
                raise GitHubUnavailable(f"status {user.status_code}")
            return _identity(user.json())

    return verify


def lookup_login(login: str) -> GitHubIdentity | None:
    """The public profile of a login, used by `medic-admin link-github`."""
    if not LOGIN.fullmatch(login):
        return None
    with httpx.Client(timeout=10, headers=HEADERS) as client:
        found = _get(client, f"/users/{login}")
    if found.status_code == 404:
        return None
    if found.status_code != 200:
        raise GitHubUnavailable(f"status {found.status_code}")
    return _identity(found.json())
