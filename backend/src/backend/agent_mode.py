"""Where the agent runs: on this machine ("local") or in AWS AgentCore ("agentcore").

"agentcore" also needs AGENTCORE_RUNTIME_ARN; a mode that is missing it is refused at
start-up, not on the first request (see agentcore.py).
"""

from collections.abc import Mapping
from typing import Literal

AgentMode = Literal["local", "agentcore"]
MODES: tuple[AgentMode, ...] = ("local", "agentcore")


class AgentModeError(Exception):
    """AGENT_MODE or a setting it needs is wrong."""


def agent_mode(settings: Mapping[str, str | None]) -> AgentMode:
    text = (settings.get("AGENT_MODE") or "").strip().lower() or "local"
    for mode in MODES:
        if text == mode:
            return mode
    raise AgentModeError("AGENT_MODE must be local or agentcore")
