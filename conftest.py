"""Shared test fakes and fixtures, in tests/helpers/. Loaded for every test, so that
the agent, backend and red-team tests use the same fakes."""

pytest_plugins = [
    "helpers.database",
    "helpers.approvals",
    "helpers.executor",
    "helpers.agent_flow",
]
