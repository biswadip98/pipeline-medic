"""Test database: a fresh copy of an empty schema for every test, dropped after.

It needs the local Postgres (`make db-up`). Without it the tests are skipped on
your machine, and fail in CI, where a skip would hide a broken setup.
"""

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from agent.propose import load_settings
from agent.rag.store import DEFAULT_URL
from backend.db import init_db
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo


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
