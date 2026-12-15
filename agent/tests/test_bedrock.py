"""The Bedrock provider (M8-1, D55). A stub client stands in for AWS: no network,
no credentials."""

from pathlib import Path
from typing import Any

import pytest
from agent.budget import CallLedger
from agent.proposal import escalation
from agent.propose import ask, propose
from agent.providers import BedrockProvider, build_provider
from botocore.exceptions import ClientError, NoCredentialsError, TokenRetrievalError

GOOD = escalation("from the model").model_dump_json()
MODEL = "global.anthropic.claude-haiku-5-5"
SETTINGS = {"LLM_PROVIDER": "bedrock", "BEDROCK_MODEL_ID": MODEL}


def reply(text: str, tokens: tuple[int, int] = (120, 30)) -> dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]},
    }


def aws_error(code: str, message: str = "boom") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}}, "Converse")


class StubClient:
    """Answers `converse` from a list, one item per call; an Exception is raised."""

    def __init__(self, *items: dict[str, Any] | Exception) -> None:
        self.items = list(items)
        self.requests: list[dict[str, Any]] = []

    def converse(self, **request: Any) -> dict[str, Any]:
        self.requests.append(request)
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def provider(client: StubClient) -> BedrockProvider:
    return BedrockProvider(MODEL, client=client)


def test_the_model_defaults_to_amazon_nova_when_unset() -> None:
    from agent.providers import DEFAULT_BEDROCK_MODEL

    chosen = build_provider({"LLM_PROVIDER": "bedrock"})
    assert chosen.model == DEFAULT_BEDROCK_MODEL == "us.amazon.nova-2-lite-v1:0"  # type: ignore[attr-defined]


def test_bedrock_is_chosen_by_name_with_the_profile_and_region_defaults() -> None:
    chosen = build_provider(SETTINGS)
    assert isinstance(chosen, BedrockProvider)
    assert (chosen._profile, chosen._region) == ("pipeline-medic", "us-east-1")
    own = build_provider(SETTINGS | {"AWS_PROFILE": "other", "AWS_REGION": "eu-west-2"})
    assert (own._profile, own._region) == ("other", "eu-west-2")  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"BEDROCK_MODEL_ID": "a b"}, "BEDROCK_MODEL_ID"),
        ({"BEDROCK_MODEL_ID": "../x"}, "BEDROCK_MODEL_ID"),
        ({"AWS_REGION": "us east"}, "AWS_REGION"),
        ({"AWS_PROFILE": "a b"}, "AWS_PROFILE"),
    ],
)
def test_bad_bedrock_settings_escalate(change: dict[str, str], message: str) -> None:
    result = propose("log", SETTINGS | change)
    assert result.escalate and message in result.reason


def test_the_request_has_the_model_system_prompt_and_turns() -> None:
    client = StubClient(reply(GOOD))
    messages = [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "the log"},
    ]
    assert provider(client).complete(messages) == GOOD
    request = client.requests[0]
    assert request["modelId"] == MODEL
    assert request["system"] == [{"text": "rules"}]
    assert request["messages"] == [{"role": "user", "content": [{"text": "the log"}]}]
    assert request["inferenceConfig"]["temperature"] == 0
    assert request["inferenceConfig"]["maxTokens"] <= 4096


def test_usage_is_the_token_counts_the_service_reports() -> None:
    model = provider(StubClient(reply(GOOD, (7, 3))))
    model.complete([{"role": "user", "content": "x"}])
    assert model.last_usage is not None
    assert (model.last_usage.prompt, model.last_usage.completion) == (7, 3)


def test_a_reply_without_counts_has_no_usage() -> None:
    body = reply(GOOD)
    body["usage"] = {"inputTokens": True, "outputTokens": -1}
    model = provider(StubClient(body))
    model.complete([{"role": "user", "content": "x"}])
    assert model.last_usage is None


def test_a_valid_reply_is_used_and_a_fenced_one_too() -> None:
    assert ask(provider(StubClient(reply(GOOD))), "log").reason == "from the model"
    fenced = f"```json\n{GOOD}\n```"
    assert ask(provider(StubClient(reply(fenced))), "log").reason == "from the model"


def test_a_bad_reply_is_retried_once_then_escalates() -> None:
    client = StubClient(reply("not json"), reply("still not json"))
    result = ask(provider(client), "log")
    assert result.escalate and len(client.requests) == 2
    # The retry shows the model what was wrong
    assert client.requests[1]["messages"][-1]["role"] == "user"
    assert len(client.requests[1]["messages"]) == 3


def test_it_recovers_from_one_bad_reply() -> None:
    client = StubClient(reply("not json"), reply(GOOD))
    assert ask(provider(client), "log").reason == "from the model"


def test_throttling_says_so_and_escalates_after_one_retry() -> None:
    client = StubClient(
        aws_error("ThrottlingException"), aws_error("ThrottlingException")
    )
    result = ask(provider(client), "log")
    assert result.escalate and len(client.requests) == 2
    assert "Bedrock rate limit reached" in result.reason


def test_an_error_message_with_an_account_id_is_not_repeated() -> None:
    hidden = "arn:aws:iam::123456789012:role/x is not allowed"
    result = ask(
        provider(
            StubClient(
                aws_error("AccessDeniedException", hidden),
                aws_error("AccessDeniedException", hidden),
            )
        ),
        "log",
    )
    assert "access denied" in result.reason and "123456789012" not in result.reason


def test_an_odd_error_code_is_not_repeated() -> None:
    result = ask(
        provider(StubClient(aws_error("x\x1b[2J secret"), aws_error("Odd"))), "log"
    )
    assert "secret" not in result.reason


@pytest.mark.parametrize(
    "error",
    [NoCredentialsError(), TokenRetrievalError(provider="sso", error_msg="expired")],
)
def test_missing_or_expired_login_tells_what_to_run(error: Exception) -> None:
    client = StubClient(error, error)
    result = ask(provider(client), "log")
    assert result.escalate
    assert "aws sso login --profile pipeline-medic" in result.reason


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"output": {}},
        {"output": {"message": {"content": []}}},
        {"output": {"message": {"content": [{"text": 5}]}}},
    ],
)
def test_a_reply_with_no_text_escalates(body: dict[str, Any]) -> None:
    result = ask(provider(StubClient(body, body)), "log")
    assert result.escalate and "no message" in result.reason


def test_an_unexpected_failure_never_crashes(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def converse(self, **request: Any) -> None:
            raise RuntimeError("secret detail")

    monkeypatch.setattr("agent.providers._bedrock_client", lambda *_: Broken())
    # `propose` is the entry point that must never raise
    result = propose("log", SETTINGS)
    assert result.escalate and "secret" not in result.reason


def test_the_client_is_built_from_the_profile_only_when_first_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[tuple[str, str]] = []

    def fake(profile: str, region: str) -> StubClient:
        built.append((profile, region))
        return StubClient(reply(GOOD))

    monkeypatch.setattr("agent.providers._bedrock_client", fake)
    model = BedrockProvider(MODEL)
    assert built == []
    model.complete([{"role": "user", "content": "x"}])
    assert built == [("pipeline-medic", "us-east-1")]


def test_bedrock_calls_count_toward_the_cap(tmp_path: Path) -> None:
    ledger = CallLedger(tmp_path / "calls.jsonl")
    client = StubClient(reply("bad"), reply("bad"), reply(GOOD))
    wrapped = ledger.wrap(provider(client), "1@abc")
    for _ in range(2):
        wrapped.complete([{"role": "user", "content": "x"}])
    assert len((tmp_path / "calls.jsonl").read_text().splitlines()) == 2


@pytest.mark.parametrize("model", [MODEL, "us.amazon.nova-2-lite-v1:0"])
def test_the_real_price_table_prices_the_bedrock_models(model: str) -> None:
    from agent.usage import price_of

    rates = price_of("Bedrock", model)
    assert rates is not None and rates["input"] > 0 and rates["output"] > rates["input"]
