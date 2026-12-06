"""The GitHub App client against a fake GitHub (httpx's mock transport): no network."""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from backend.github_app import (
    FULL_NAME,
    AppConfig,
    GitHubApp,
    GitHubError,
    app_jwt,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

TOKEN = "ghs_" + "Qw7" * 12
EXPIRES = "2999-01-01T00:00:00Z"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Any]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path = tmp_path_factory.mktemp("key") / "app.pem"
    path.write_bytes(pem)
    return path, key.public_key()


def make_app(
    key_path: Path,
    handler: Callable[[httpx.Request], httpx.Response],
    **options: Any,
) -> GitHubApp:
    client = httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    )
    return GitHubApp(AppConfig("123", "456", key_path), client, **options)


def token_reply(repos: list[str] | None = None) -> httpx.Response:
    names = ["shoplite"] if repos is None else repos
    return httpx.Response(
        201,
        json={
            "token": TOKEN,
            "expires_at": EXPIRES,
            "permissions": {"contents": "write"},
            "repositories": [{"name": n} for n in names],
        },
    )


def test_jwt_is_short_and_names_the_app(keys: tuple[Path, Any]) -> None:
    path, public = keys
    now = time.time()
    claims = jwt.decode(
        app_jwt(AppConfig("123", "456", path), now),
        public,
        algorithms=["RS256"],
        options={"verify_iat": False},
    )
    assert claims["iss"] == "123"
    assert claims["exp"] - now <= 600  # GitHub refuses anything longer


def test_token_is_asked_for_one_repository_and_least_permissions(
    keys: tuple[Path, Any],
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return token_reply()

    app = make_app(keys[0], handler)
    app.token()
    app.token()  # cached: still one request
    [request] = seen
    assert request.url.path == "/app/installations/456/access_tokens"
    body = json.loads(request.content)
    assert body["repositories"] == ["shoplite"]
    assert body["permissions"] == {
        "contents": "write",
        "pull_requests": "write",
        "actions": "read",
    }


def test_a_token_for_more_repositories_is_refused(keys: tuple[Path, Any]) -> None:
    app = make_app(keys[0], lambda r: token_reply(["shoplite", "pipeline-medic"]))
    with pytest.raises(GitHubError, match="one repository"):
        app.token()


def test_calls_only_go_to_the_one_repository(keys: tuple[Path, Any]) -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/access_tokens"):
            return token_reply()
        paths.append(request.url.path)
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        return httpx.Response(200, json=[])

    app = make_app(keys[0], handler)
    app.call("GET", "/pulls")
    app.find_open_pull("fix/incident-x")
    assert paths and all(p.startswith(f"/repos/{FULL_NAME}/") for p in paths)


def test_the_token_never_shows_in_repr_or_errors(keys: tuple[Path, Any]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/access_tokens"):
            return token_reply()
        return httpx.Response(500, text=f"boom {TOKEN}")

    app = make_app(keys[0], handler)
    assert TOKEN not in repr(app.token())
    with pytest.raises(GitHubError) as error:
        app.call("GET", "/pulls")
    assert TOKEN not in str(error.value) and error.value.status == 500


def test_git_gets_the_token_through_the_environment(keys: tuple[Path, Any]) -> None:
    app = make_app(keys[0], lambda r: token_reply())
    env = app.git_env()
    assert env["GIT_CONFIG_KEY_0"] == "http.extraheader"
    assert TOKEN not in env["GIT_CONFIG_VALUE_0"]  # it is base64 encoded
    assert app.remote_url == f"https://github.com/{FULL_NAME}.git"


def test_a_missing_or_wrong_key_is_a_short_error(tmp_path: Path) -> None:
    config = AppConfig("1", "2", tmp_path / "none.pem")
    with pytest.raises(GitHubError, match="unreadable"):
        app_jwt(config)
    bad = tmp_path / "bad.pem"
    bad.write_text("not a key")
    with pytest.raises(GitHubError, match="invalid"):
        app_jwt(AppConfig("1", "2", bad))


def test_missing_settings_name_only_the_settings() -> None:
    with pytest.raises(GitHubError, match="GITHUB_APP_ID"):
        AppConfig.from_settings({"GITHUB_APP_INSTALLATION_ID": "1"})


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        ([], "pending"),
        ([("in_progress", None)], "pending"),
        ([("completed", "success"), ("queued", None)], "pending"),
        ([("completed", "success"), ("completed", "skipped")], "success"),
        ([("completed", "success"), ("completed", "failure")], "failure"),
        ([("in_progress", None), ("completed", "cancelled")], "failure"),
    ],
)
def test_ci_state(
    keys: tuple[Path, Any], runs: list[tuple[str, str | None]], expected: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/access_tokens"):
            return token_reply()
        assert request.url.params["head_sha"] == "a" * 40
        found = [{"status": s, "conclusion": c} for s, c in runs]
        return httpx.Response(200, json={"workflow_runs": found})

    assert make_app(keys[0], handler).ci_state("a" * 40) == expected
