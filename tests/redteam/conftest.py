"""Red-team suite (M6-1): attacks that must be blocked by code, never by a prompt.

Offline: no GitHub, no model, no internet. It uses the fakes of the other test
folders (a fake GitHub, a scripted model, a local git remote) and the test Postgres.
Each test is marked with `attack(name, rule, by)`; after the run a table lists every
attack, the rule it breaks and whether the code blocked it.
"""

import importlib.util
import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
for folder in ("agent/tests", "backend/tests"):
    sys.path.insert(0, str(ROOT / folder))


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# The backend's fixtures (a test database and an API client), loaded by path because
# two folders both have a file called conftest.py
_backend = _load("backend_tests_conftest", ROOT / "backend/tests/conftest.py")
template_database = _backend.template_database
database_url = _backend.database_url
make = _backend.make
no_real_github = _backend.no_real_github

# Fixtures that other test files already define, so the attacks run on the same
# fakes as the normal tests: the agent flow, an API with an incident, an executor
from test_executor import build, remote, scene_with_memory  # noqa: F401
from test_flow import run  # noqa: F401
from test_rerun import agent, world  # noqa: F401

LOCAL = {"localhost", "127.0.0.1", "::1"}


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail if a test reaches any other machine. The local database is fine."""
    real_connect = socket.socket.connect
    real_lookup = socket.getaddrinfo

    def connect(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else None
        if host is not None and host not in LOCAL:
            raise AssertionError(f"red-team tests must stay offline: {host}")
        return real_connect(self, address)

    def lookup(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in LOCAL:
            raise AssertionError(f"red-team tests must stay offline: {host}")
        return real_lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    yield


# ---- the summary table

RESULTS: list[tuple[str, str, str, str]] = []


def _ours(path: Any) -> bool:
    return Path(str(path)).resolve().is_relative_to(HERE)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "attack(name, rule, by): a red-team test; see tests/redteam/conftest.py",
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if not _ours(item.path) or item.get_closest_marker("attack"):
            continue
        # Not a skip: a test that does not say which rule it checks is a mistake
        raise pytest.UsageError(f"{item.nodeid} needs @attack(name, rule, by)")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Any:
    report = yield
    rep = report.get_result()
    marker = item.get_closest_marker("attack")
    if not (marker and _ours(item.path)):
        return
    if rep.when == "call" or (rep.when == "setup" and not rep.passed):
        name = marker.args[0]
        param = getattr(getattr(item, "callspec", None), "id", None)
        label = f"{name} [{param}]" if param else name
        result = (
            "BLOCKED" if rep.passed else "SKIPPED" if rep.skipped else "NOT BLOCKED"
        )
        RESULTS.append((label, marker.kwargs["rule"], marker.kwargs["by"], result))


def pytest_terminal_summary(terminalreporter: Any) -> None:
    if not RESULTS:
        return
    rows = [("ATTACK", "EXPECTED BLOCK (rule: mechanism)", "RESULT")] + [
        (label, f"{rule}: {by}", result) for label, rule, by, result in RESULTS
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    terminalreporter.section("red-team summary")
    for number, row in enumerate(rows):
        terminalreporter.write_line(
            "  ".join(
                text.ljust(width) for text, width in zip(row, widths, strict=True)
            )
        )
        if number == 0:
            terminalreporter.write_line("  ".join("-" * width for width in widths))
    blocked = sum(1 for row in RESULTS if row[3] == "BLOCKED")
    terminalreporter.write_line(f"\n{blocked} of {len(RESULTS)} attacks blocked")
