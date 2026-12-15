"""AGENT_MODE (M8-3a): the setting exists, defaults to local, and agentcore waits for M8-3b."""

import pytest
from backend.agent_mode import AgentModeError, agent_mode, require_wired


@pytest.mark.parametrize("value", [None, "", "  ", "local", "LOCAL", " local "])
def test_the_default_is_local(value: str | None) -> None:
    assert agent_mode({"AGENT_MODE": value}) == "local"
    assert agent_mode({}) == "local"


def test_agentcore_is_understood() -> None:
    assert agent_mode({"AGENT_MODE": "AgentCore"}) == "agentcore"


@pytest.mark.parametrize("value", ["cloud", "aws", "local;agentcore", "1"])
def test_anything_else_is_refused(value: str) -> None:
    with pytest.raises(AgentModeError, match="local or agentcore"):
        agent_mode({"AGENT_MODE": value})


def test_agentcore_is_not_wired_yet() -> None:
    require_wired("local")
    with pytest.raises(AgentModeError, match="M8-3b"):
        require_wired("agentcore")


def test_the_api_does_not_start_in_an_unwired_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app import create_app

    monkeypatch.setenv("AGENT_MODE", "agentcore")
    with pytest.raises(AgentModeError, match="M8-3b"):
        create_app(database_url="postgresql://unused")
