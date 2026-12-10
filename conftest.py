"""Shared test fakes and fixtures, in tests/helpers/. Loaded for every test, so that
the agent, backend and red-team tests use the same fakes."""

import os

# Tests never send traces, even when a Phoenix happens to run on this machine
os.environ["TRACING"] = "off"

pytest_plugins = [
    "helpers.database",
    "helpers.approvals",
    "helpers.executor",
    "helpers.agent_flow",
]
