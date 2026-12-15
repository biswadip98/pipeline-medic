"""Where the agent runs: on this machine ("local") or in AWS AgentCore ("agentcore").

M8-3a only adds the setting. Calling the cloud runtime is M8-3b, so "agentcore" is
refused at start-up for now: a half-wired mode must not look like it works.
"""

from collections.abc import Mapping
from typing import Literal

AgentMode = Literal["local", "agentcore"]
MODES: tuple[AgentMode, ...] = ("local", "agentcore")


class AgentModeError(Exception):
    """AGENT_MODE is wrong, or names a mode that is not wired yet."""


def agent_mode(settings: Mapping[str, str | None]) -> AgentMode:
    text = (settings.get("AGENT_MODE") or "").strip().lower() or "local"
    for mode in MODES:
        if text == mode:
            return mode
    raise AgentModeError("AGENT_MODE must be local or agentcore")


def require_wired(mode: AgentMode) -> None:
    if mode != "local":
        raise AgentModeError(
            "AGENT_MODE=agentcore is not wired yet (M8-3b): use local for now"
        )
