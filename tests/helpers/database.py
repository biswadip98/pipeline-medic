"""The test database: a fresh copy of an empty schema for every test, dropped after,
and an API client on it. Registered for all tests by the root conftest.py.

It needs the local Postgres (`make db-up`). Without it the tests are skipped on
your machine, and fail in CI, where a skip would hide a broken setup.
"""

import os
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
import pytest
from agent.propose import load_settings
from agent.rag.store import DEFAULT_URL
from backend.app import create_app
from backend.db import init_db
from backend.runner import Diagnose
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from helpers.backend_support import add_user


def refuse_real_github(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may reach GitHub: an approval would otherwise start a real execution."""

    def refuse() -> None:
        raise AssertionError("a test tried to use the real GitHub")

    monkeypatch.setattr("backend.app.real_hub", refuse)
    # Nor the real memory: it would load the embedding model
    monkeypatch.setattr("backend.app.real_memories", lambda settings: refuse())


def _url(database: str) -> str:
    base = load_settings().get("DATABASE_URL") or DEFAULT_URL
    return make_conninfo(**{**conninfo_to_dict(base), "dbname": database})


def _admin() -> psycopg.Connection:
    # CREATE DATABASE cannot run inside a transaction
    return psycopg.connect(_url("postgres"), autocommit=True, connect_timeout=3)


@pytest.fixture(scope="session")
def template_database() -> Iterator[str]:
    name = f"pm_template_{uuid.uuid4().hex[:8]}"
    try:
        admin = _admin()
    except psycopg.OperationalError:
        message = "no test database: run `make db-up`"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    with admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        init_db(_url(name))
        yield name
        admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture
def database_url(template_database: str) -> Iterator[str]:
    name = f"pm_test_{uuid.uuid4().hex[:8]}"
    with _admin() as admin:
        admin.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                sql.Identifier(name), sql.Identifier(template_database)
            )
        )
        yield _url(name)
        admin.execute(
            sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
        )


@pytest.fixture
def make(database_url: str) -> Callable[..., TestClient]:
    def build(diagnose: Diagnose, **options: Any) -> TestClient:
        # Approving does not execute here: test_executor.py covers that
        options.setdefault("execute", lambda incident_id: None)
        app = create_app(database_url, diagnose, **options)
        # Errors become 500 answers, as they would for a real caller. The client
        # is logged in as an investigator who started the incidents
        client = TestClient(app, raise_server_exceptions=False)
        client.headers.update(add_user(database_url, "ida", "investigator"))
        return client

    return build
