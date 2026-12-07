"""uv run medic-admin create-user"""

import pytest
from backend.admin import main
from backend.app import create_app
from fastapi.testclient import TestClient
from helpers.backend_support import rows


@pytest.fixture(autouse=True)
def use_test_database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)


def test_it_prints_a_token_once_and_the_token_works(
    database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["create-user", "--name", "ada", "--role", "admin"]) == 0
    token = capsys.readouterr().out.splitlines()[-1]
    assert token.startswith("pm_") and len(token) > 40
    [user] = rows(database_url, "SELECT * FROM users")
    assert user["name"] == "ada" and user["role"] == "admin"
    assert token not in str(user) and token not in str(
        rows(database_url, "SELECT * FROM audit_log")
    )
    client = TestClient(create_app(database_url, lambda pr: {}))
    response = client.get("/incidents", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert rows(database_url, "SELECT actor, action FROM audit_log")[0] == {
        "actor": "medic-admin",
        "action": "user.created",
    }


def test_a_name_can_be_used_once(
    capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    assert main(["create-user", "--name", "ada", "--role", "viewer"]) == 0
    capsys.readouterr()
    assert main(["create-user", "--name", "ada", "--role", "admin"]) == 1
    assert "already exists" in capsys.readouterr().err
    assert len(rows(database_url, "SELECT * FROM users")) == 1


@pytest.mark.parametrize(
    "args",
    [
        ["--name", "ada", "--role", "root"],
        ["--name", "Ada Lovelace", "--role", "admin"],
        ["--name", "", "--role", "admin"],
        ["--role", "admin"],
    ],
)
def test_bad_arguments_create_nobody(args: list[str], database_url: str) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["create-user", *args])
    assert stop.value.code == 2
    assert rows(database_url, "SELECT * FROM users") == []


def test_a_rotated_token_replaces_the_old_one(
    database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["create-user", "--name", "ada", "--role", "approver"])
    old = capsys.readouterr().out.splitlines()[-1]
    assert main(["rotate-token", "--name", "ada"]) == 0
    new = capsys.readouterr().out.splitlines()[-1]
    assert new.startswith("pm_") and new != old
    client = TestClient(create_app(database_url, lambda pr: {}))
    ask = lambda t: client.get("/incidents", headers={"Authorization": f"Bearer {t}"})
    assert ask(old).status_code == 401 and ask(new).status_code == 200
    # Same user, same role; neither token is stored or logged
    [user] = rows(database_url, "SELECT name, role FROM users")
    assert user == {"name": "ada", "role": "approver"}
    dump = str(rows(database_url, "SELECT * FROM users, audit_log"))
    assert old not in dump and new not in dump
    assert "user.token_rotated" in dump


def test_rotating_nobody_fails(
    capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    assert main(["rotate-token", "--name", "ghost"]) == 1
    assert "no user" in capsys.readouterr().err
