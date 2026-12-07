"""Sign in with GitHub: the API asks GitHub itself, and only linked people get in."""

from collections.abc import Callable
from typing import ClassVar, Self

import httpx
import pytest
from backend.admin import link_github, main
from backend.db import connect
from backend.github_login import (
    GitHubIdentity,
    GitHubUnavailable,
    lookup_login,
    real_verifier,
)
from fastapi.testclient import TestClient
from helpers.backend_support import Agent, actions, add_user, rows

ADA = GitHubIdentity(4242, "Ada-Dev")
GITHUB_TOKEN = "gho_" + "Qr7" * 12


def fake_github(
    identity: GitHubIdentity | None,
) -> Callable[[str], GitHubIdentity | None]:
    return lambda token: identity if token == GITHUB_TOKEN else None


def linked_client(
    make: Callable[..., TestClient],
    database_url: str,
    role: str = "approver",
    identity: GitHubIdentity | None = ADA,
) -> TestClient:
    add_user(database_url, "ada", role)
    assert link_github(database_url, "ada", ADA.login, lambda login: ADA) is None
    client = make(Agent(), verify_github=fake_github(identity))
    client.headers.pop("Authorization")
    return client


def sign_in(client: TestClient, token: str = GITHUB_TOKEN):  # type: ignore[no-untyped-def]
    return client.post("/auth/github", json={"access_token": token})


def test_a_linked_person_gets_a_session_that_works_like_a_token(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(make, database_url)
    response = sign_in(client)
    assert response.status_code == 201
    body = response.json()
    assert (body["name"], body["role"]) == ("ada", "approver")
    assert body["session_token"].startswith("pms_")
    me = client.get("/me", headers={"Authorization": f"Bearer {body['session_token']}"})
    assert me.json() == {"name": "ada", "role": "approver", "via": "github"}
    # Only a hash is kept; GitHub's token is never stored
    dump = str(rows(database_url, "SELECT * FROM sessions")) + str(
        rows(database_url, "SELECT * FROM audit_log")
    )
    assert body["session_token"] not in dump and GITHUB_TOKEN not in dump
    assert "auth.github_login" in actions(database_url)


def test_the_session_ends_after_eight_hours(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(make, database_url)
    token = sign_in(client).json()["session_token"]
    [session] = rows(
        database_url,
        "SELECT expires_at - created_at AS length FROM sessions",
    )
    assert session["length"].total_seconds() == 8 * 3600
    with connect(database_url) as connection:
        connection.execute(
            "UPDATE sessions SET expires_at = now() - interval '1 second'"
        )
    expired = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert expired.status_code == 401


def test_an_unlinked_github_account_is_refused_and_recorded(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(make, database_url, identity=GitHubIdentity(999, "stranger"))
    response = sign_in(client)
    assert response.status_code == 403
    assert rows(database_url, "SELECT * FROM sessions") == []
    [entry] = rows(
        database_url,
        "SELECT actor, details FROM audit_log WHERE action = 'auth.github_refused'",
    )
    assert entry["actor"] == "unknown" and entry["details"] == {
        "github_login": "stranger"
    }


def test_a_released_login_name_taken_by_someone_else_gets_nothing(
    make: Callable[..., TestClient], database_url: str
) -> None:
    # Same login name, different account id
    client = linked_client(make, database_url, identity=GitHubIdentity(777, ADA.login))
    assert sign_in(client).status_code == 403


def test_the_same_account_under_a_new_login_name_still_gets_in(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(
        make, database_url, identity=GitHubIdentity(ADA.id, "ada-new")
    )
    assert sign_in(client).status_code == 201


def test_a_token_github_does_not_accept_is_refused(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(make, database_url)
    assert sign_in(client, "gho_wrong").status_code == 401
    assert rows(database_url, "SELECT * FROM sessions") == []
    assert "auth.failed" in actions(database_url)


def test_the_api_ignores_any_claim_about_who_the_person_is(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(make, database_url, identity=GitHubIdentity(999, "stranger"))
    response = client.post(
        "/auth/github",
        json={"access_token": GITHUB_TOKEN, "login": "ada", "name": "ada"},
    )
    assert response.status_code == 422
    assert sign_in(client).status_code == 403


def test_when_github_cannot_be_asked_nobody_gets_in(
    make: Callable[..., TestClient], database_url: str
) -> None:
    def down(token: str) -> GitHubIdentity | None:
        raise GitHubUnavailable("timeout")

    add_user(database_url, "ada", "admin")
    client = make(Agent(), verify_github=down)
    assert sign_in(client).status_code == 502
    assert rows(database_url, "SELECT * FROM sessions") == []


def test_logging_out_ends_the_session_on_the_server(
    make: Callable[..., TestClient], database_url: str
) -> None:
    client = linked_client(make, database_url)
    headers = {"Authorization": f"Bearer {sign_in(client).json()['session_token']}"}
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/me", headers=headers).status_code == 401
    assert "auth.logout" in actions(database_url)


def test_rotating_a_token_ends_that_users_sessions(
    make: Callable[..., TestClient], database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    client = linked_client(make, database_url)
    headers = {"Authorization": f"Bearer {sign_in(client).json()['session_token']}"}
    assert main(["rotate-token", "--name", "ada"]) == 0
    assert client.get("/me", headers=headers).status_code == 401


def test_link_github_checks_the_user_and_the_account(database_url: str) -> None:
    add_user(database_url, "ada", "viewer")
    add_user(database_url, "bob", "viewer")
    assert "no user" in str(link_github(database_url, "ghost", "x", lambda login: ADA))
    assert "GitHub has no user" in str(
        link_github(database_url, "ada", "nobody", lambda login: None)
    )
    assert link_github(database_url, "ada", "x", lambda login: ADA) is None
    # One GitHub account cannot belong to two users
    assert "already linked" in str(
        link_github(database_url, "bob", "x", lambda login: ADA)
    )
    [row] = rows(
        database_url, "SELECT github_id, github_login FROM users WHERE name = 'ada'"
    )
    assert row == {"github_id": 4242, "github_login": "Ada-Dev"}
    assert "user.github_linked" in actions(database_url)


def test_link_github_reports_github_being_down(database_url: str) -> None:
    def down(login: str) -> GitHubIdentity | None:
        raise GitHubUnavailable("timeout")

    add_user(database_url, "ada", "viewer")
    assert "could not be asked" in str(link_github(database_url, "ada", "x", down))


class FakeClient:
    """Stands in for httpx.Client: answers by path, so no test reaches GitHub."""

    answers: ClassVar[dict[str, httpx.Response]] = {}
    calls: ClassVar[list[tuple[str, dict[str, object]]]] = []

    def __init__(self, **options: object) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def _answer(self, url: str, **kwargs: object) -> httpx.Response:
        FakeClient.calls.append((url, kwargs))
        return FakeClient.answers[url.removeprefix("https://api.github.com")]

    get = post = _answer


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> type[FakeClient]:
    FakeClient.answers, FakeClient.calls = {}, []
    monkeypatch.setattr("backend.github_login.httpx.Client", FakeClient)
    return FakeClient


def test_the_real_check_asks_whether_the_token_belongs_to_our_app(
    github: type[FakeClient],
) -> None:
    github.answers = {
        "/applications/cid/token": httpx.Response(200, json={}),
        "/user": httpx.Response(200, json={"id": 5, "login": "ada"}),
    }
    assert real_verifier("cid", "secret")("tok") == GitHubIdentity(5, "ada")
    assert [url for url, _ in github.calls] == [
        "https://api.github.com/applications/cid/token",
        "https://api.github.com/user",
    ]
    assert github.calls[0][1]["auth"] == ("cid", "secret")


def test_a_token_from_another_app_or_a_dead_token_gives_none(
    github: type[FakeClient],
) -> None:
    github.answers = {"/applications/cid/token": httpx.Response(404, json={})}
    assert real_verifier("cid", "secret")("tok") is None
    github.answers = {
        "/applications/cid/token": httpx.Response(200, json={}),
        "/user": httpx.Response(401, json={}),
    }
    assert real_verifier("cid", "secret")("tok") is None


def test_without_the_app_keys_the_real_check_refuses_instead_of_skipping() -> None:
    with pytest.raises(GitHubUnavailable):
        real_verifier(None, None)("tok")


def test_a_login_lookup_rejects_odd_names_without_asking_github(
    github: type[FakeClient],
) -> None:
    assert lookup_login("../admin") is None and github.calls == []
    github.answers = {"/users/ada": httpx.Response(200, json={"id": 5, "login": "ada"})}
    assert lookup_login("ada") == GitHubIdentity(5, "ada")
