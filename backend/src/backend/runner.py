"""How the API runs the agent. The API gets this as a function, so that tests can
give it a different one."""

from collections.abc import Callable, Mapping
from typing import Any

from agent.cli import build_deps
from agent.evidence import head_commit
from agent.flow import diagnose

from backend.agent_mode import agent_mode
from backend.agentcore import AgentCoreRunner
from backend.approvals import HeadCommit

# PR number in, the agent's saved record out (see agent.flow.Steps.save)
Diagnose = Callable[[int], dict[str, Any]]


def run_agent(pr_number: int) -> dict[str, Any]:
    # Built per run: it reads .env, so a changed provider applies at once
    return diagnose(pr_number, build_deps())["record"]


def run_head_commit(pr_number: int) -> str:
    """The PR's newest commit, asked of GitHub now, through the read-only MCP tool."""
    return head_commit(build_deps().server, pr_number)


def runners(settings: Mapping[str, str | None]) -> tuple[Diagnose, HeadCommit]:
    """The two functions the API needs, for AGENT_MODE: here, or in AgentCore (D60)."""
    if agent_mode(settings) == "local":
        return run_agent, run_head_commit
    runner = AgentCoreRunner.from_settings(settings)
    return runner.diagnose, runner.head_commit
