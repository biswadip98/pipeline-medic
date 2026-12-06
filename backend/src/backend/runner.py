"""How the API runs the agent. The API gets this as a function, so that tests can
give it a different one."""

from collections.abc import Callable
from typing import Any

from agent.cli import build_deps
from agent.evidence import head_commit
from agent.flow import diagnose

# PR number in, the agent's saved record out (see agent.flow.Steps.save)
Diagnose = Callable[[int], dict[str, Any]]


def run_agent(pr_number: int) -> dict[str, Any]:
    # Built per run: it reads .env, so a changed provider applies at once
    return diagnose(pr_number, build_deps())["record"]


def run_head_commit(pr_number: int) -> str:
    """The PR's newest commit, asked of GitHub now, through the read-only MCP tool."""
    return head_commit(build_deps().server, pr_number)
