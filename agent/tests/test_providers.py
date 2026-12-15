import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from agent.proposal import escalation
from agent.propose import ask, load_settings, propose
from agent.providers import (
    GroqProvider,
    Message,
    MockProvider,
    OpenRouterProvider,
    ProviderError,
    build_provider,
)

GOOD = escalation("from the model").model_dump_json()
OPENROUTER = {
    "LLM_PROVIDER": "openrouter",
    "OPENROUTER_API_KEY": "test-key",
    "OPENROUTER_MODEL": "some/model:free",
}


class Scripted:
    """A fake model that gives the listed replies, one per call."""

    def __init__(self, *replies: str | Exception) -> None:
        self.replies = list(replies)
        self.calls: list[list[Message]] = []

    def complete(self, messages: list[Message]) -> str:
        self.calls.append(messages)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_mock_is_the_default_and_escalates() -> None:
    assert isinstance(build_provider({}), MockProvider)
    result = propose("log", {"LLM_PROVIDER": "mock"})
    assert result.escalate and "mock" in result.reason


def test_openrouter_is_chosen_by_name() -> None:
    assert isinstance(build_provider(OPENROUTER), OpenRouterProvider)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"LLM_PROVIDER": "nope"}, "mock, openrouter, groq or bedrock"),
        ({"OPENROUTER_API_KEY": ""}, "not set"),
        ({"OPENROUTER_API_KEY": "two words"}, "invalid characters"),
        ({"OPENROUTER_MODEL": ""}, "free model"),
        ({"OPENROUTER_MODEL": "some/paid-model"}, "free model"),
    ],
)
def test_bad_settings_escalate(change: dict[str, str], message: str) -> None:
    result = propose("log", OPENROUTER | change)
    assert result.escalate and message in result.reason


@pytest.mark.parametrize("reply", [GOOD, f"```json\n{GOOD}\n```"])
def test_a_valid_reply_is_used_at_once(reply: str) -> None:
    model = Scripted(reply)
    assert ask(model, "log").reason == "from the model"
    assert len(model.calls) == 1


def test_an_invalid_reply_is_retried_once() -> None:
    model = Scripted("not json", GOOD)
    assert ask(model, "log").reason == "from the model"
    # The retry shows the model its bad reply and asks again
    assert model.calls[1][-2] == {"role": "assistant", "content": "not json"}


@pytest.mark.parametrize(
    "bad", ["not json", "", "{}", "[1]", ProviderError("request failed")]
)
def test_two_failures_escalate(bad: str | Exception) -> None:
    model = Scripted(bad, bad, GOOD)
    result = ask(model, "log")
    assert result.escalate and "after 2 attempts" in result.reason
    assert len(model.calls) == 2


def test_unexpected_errors_escalate_without_their_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(self: MockProvider, messages: list[Message]) -> str:
        raise RuntimeError("secret-detail")

    monkeypatch.setattr(MockProvider, "complete", explode)
    result = propose("log", {})
    assert result.escalate and "RuntimeError" in result.reason
    assert "secret-detail" not in result.reason


def openrouter(
    handler: Callable[[httpx.Request], httpx.Response],
) -> OpenRouterProvider:
    """An OpenRouter provider whose requests are answered in memory."""
    return OpenRouterProvider(
        "test-key", "some/model:free", httpx.MockTransport(handler)
    )


def test_openrouter_sends_the_key_and_model() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": GOOD}}]})

    assert ask(openrouter(handler), "log").reason == "from the model"
    assert seen[0].headers["Authorization"] == "Bearer test-key"
    assert json.loads(seen[0].content)["model"] == "some/model:free"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(429),
        httpx.Response(302, headers={"Location": "https://example.invalid"}),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
    ],
)
def test_openrouter_bad_responses_escalate(response: httpx.Response) -> None:
    assert ask(openrouter(lambda request: response), "log").escalate


def test_openrouter_network_failure_escalates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    result = ask(openrouter(handler), "log")
    assert result.escalate and "ConnectTimeout" in result.reason


GROQ = {
    "LLM_PROVIDER": "groq",
    "GROQ_API_KEY": "test-key",
    "GROQ_MODEL": "openai/gpt-oss-20b",
}


def groq(handler: Callable[[httpx.Request], httpx.Response]) -> GroqProvider:
    return GroqProvider("test-key", "openai/gpt-oss-20b", httpx.MockTransport(handler))


def test_groq_is_chosen_by_name() -> None:
    assert isinstance(build_provider(GROQ), GroqProvider)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"GROQ_API_KEY": ""}, "GROQ_API_KEY is not set"),
        ({"GROQ_API_KEY": "two words"}, "invalid characters"),
        ({"GROQ_MODEL": ""}, "GROQ_MODEL"),
        ({"GROQ_MODEL": "a b"}, "GROQ_MODEL"),
        ({"GROQ_MODEL": "../x"}, "GROQ_MODEL"),
    ],
)
def test_bad_groq_settings_escalate(change: dict[str, str], message: str) -> None:
    result = propose("log", GROQ | change)
    assert result.escalate and message in result.reason


def test_groq_sends_the_key_the_model_and_asks_for_json() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": GOOD}}]})

    assert ask(groq(handler), "log").reason == "from the model"
    body = json.loads(seen[0].content)
    assert seen[0].url.host == "api.groq.com"
    assert seen[0].headers["Authorization"] == "Bearer test-key"
    assert body["model"] == "openai/gpt-oss-20b"
    assert body["response_format"] == {"type": "json_object"}


def test_a_groq_rate_limit_says_so_and_escalates_after_one_retry() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(429, headers={"retry-after": "12"})

    result = ask(groq(handler), "log")
    assert result.escalate and len(calls) == 2
    assert "Groq rate limit reached (HTTP 429)" in result.reason
    assert "about 12 seconds" in result.reason


def test_a_hostile_retry_after_is_not_repeated() -> None:
    response = httpx.Response(429, headers={"retry-after": "5\x1b[2J secret"})
    result = ask(groq(lambda request: response), "log")
    assert "429" in result.reason and "secret" not in result.reason


def test_groq_recovers_from_one_bad_reply() -> None:
    replies = iter(["not json", GOOD])

    def handler(request: httpx.Request) -> httpx.Response:
        content = next(replies)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    assert ask(groq(handler), "log").reason == "from the model"


def test_environment_wins_over_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_PROVIDER=openrouter\nOPENROUTER_MODEL=a/b:free\n")
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    settings = load_settings(env_file)
    assert settings["LLM_PROVIDER"] == "mock"
    assert settings["OPENROUTER_MODEL"] == "a/b:free"


# ---- inside AWS the role gives the credentials, not a laptop profile (D57)


def test_bedrock_uses_the_laptop_profile_by_default() -> None:
    from agent.providers import BedrockProvider, build_provider

    provider = build_provider({"LLM_PROVIDER": "bedrock"})
    assert isinstance(provider, BedrockProvider)
    assert provider._profile == "pipeline-medic"


def test_bedrock_in_the_cloud_has_no_profile_unless_one_is_named() -> None:
    from agent.providers import BedrockProvider, build_provider

    cloud = {"LLM_PROVIDER": "bedrock", "AGENT_RUNTIME": "cloud"}
    provider = build_provider(cloud)
    assert isinstance(provider, BedrockProvider) and provider._profile is None
    named = build_provider({**cloud, "AWS_PROFILE": "other"})
    assert isinstance(named, BedrockProvider) and named._profile == "other"
