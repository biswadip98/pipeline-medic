"""The failing logs saved from one run of each chaos scenario, as the agent sees them."""

from pathlib import Path

from mcp_server.logs import failing_part

FOLDER = Path(__file__).resolve().parents[2] / "agent" / "tests" / "fixtures" / "chaos"
EXPECTED = {
    "py-missing-dep": "RB-001",
    "py-test-failure": "RB-002",
    "py-lint": "RB-003",
    "py-dep-conflict": "RB-004",
    "docker-bad-base": "RB-005",
    "missing-env": "RB-006",
    "npm-lock-drift": "RB-007",
    "ts-compile": "RB-008",
    "flaky-test": "NO_MATCH",
    "workflow-bad-action": "NO_MATCH",
}


def load(name: str) -> str:
    return failing_part((FOLDER / f"{name}.log").read_text(encoding="utf-8"))
