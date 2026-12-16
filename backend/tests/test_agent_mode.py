"""AGENT_MODE: local by default; agentcore needs its runtime ARN and is checked at start-up."""

import pytest
from backend.agent_mode import AgentModeError, agent_mode
from backend.agentcore import AgentCoreConfig
from backend.runner import run_agent, run_head_commit, runners

ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/pipeline_medic_agent-AbC123"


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


def test_local_mode_uses_the_local_agent() -> None:
    assert runners({}) == (run_agent, run_head_commit)


@pytest.mark.parametrize(
    "arn", [None, "", "not an arn", ARN + "/extra", "arn:aws:s3:::b"]
)
def test_agentcore_needs_a_valid_runtime_arn(arn: str | None) -> None:
    with pytest.raises(AgentModeError, match="AGENTCORE_RUNTIME_ARN"):
        runners({"AGENT_MODE": "agentcore", "AGENTCORE_RUNTIME_ARN": arn})


def test_the_region_comes_from_the_arn_and_the_profile_is_the_sso_one() -> None:
    config = AgentCoreConfig.from_settings({"AGENTCORE_RUNTIME_ARN": ARN})
    assert (config.region, config.profile) == ("us-east-1", "pipeline-medic")
    named = AgentCoreConfig.from_settings(
        {"AGENTCORE_RUNTIME_ARN": ARN, "AWS_PROFILE": "other"}
    )
    assert named.profile == "other"


def test_the_api_does_not_start_in_agentcore_mode_without_an_arn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app import create_app

    monkeypatch.setenv("AGENT_MODE", "agentcore")
    # Empty, not deleted: the real .env may hold the ARN, and the environment wins
    monkeypatch.setenv("AGENTCORE_RUNTIME_ARN", "")
    with pytest.raises(AgentModeError, match="AGENTCORE_RUNTIME_ARN"):
        create_app(database_url="postgresql://unused")
