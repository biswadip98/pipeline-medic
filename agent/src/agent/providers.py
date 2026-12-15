"""Where the answer comes from. LLM_PROVIDER picks one."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

import httpx

from agent.proposal import escalation

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT_SECONDS = 60.0
# Amazon's own model, billed by AWS itself (no Marketplace agreement, D55), through
# the US geo profile so that processing stays in US regions
DEFAULT_BEDROCK_MODEL = "us.amazon.nova-2-lite-v1:0"
DEFAULT_BEDROCK_PROFILE = "pipeline-medic"
DEFAULT_BEDROCK_REGION = "us-east-1"
# A proposal is a small JSON object; the cap stops a runaway answer from costing more
BEDROCK_MAX_TOKENS = 4096

Message = dict[str, str]


@dataclass(frozen=True)
class Usage:
    """Tokens the service says a call used."""

    prompt: int
    completion: int


def _usage(body: object) -> Usage | None:
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    # bool is an int in Python; a service sending true is not sending a count
    if all(type(n) is int and n >= 0 for n in (prompt, completion)):
        return Usage(prompt, completion)
    return None


class ProviderError(Exception):
    """The provider cannot answer. The text must never contain a secret."""


class Provider(Protocol):
    def complete(self, messages: list[Message]) -> str:
        """Send the conversation and return the model's reply as text."""
        ...


class MockProvider:
    """A fixed answer, with no network. Used by default and in tests."""

    model = "mock"
    label = "mock"
    last_usage: Usage | None = None

    def complete(self, messages: list[Message]) -> str:
        return escalation("mock provider: no model was asked").model_dump_json()


def _check_key(name: str, api_key: str) -> None:
    if not api_key:
        raise ProviderError(f"{name} is not set")
    # A stray space or newline would end up in an HTTP header
    if not (api_key.isascii() and api_key.isprintable() and " " not in api_key):
        raise ProviderError(f"{name} has invalid characters")


class ChatProvider:
    """Any service with the OpenAI-style /chat/completions API."""

    url = ""
    label = ""
    # Added to every request body, such as a switch for JSON-only answers
    extra: ClassVar[dict[str, object]] = {}

    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._transport = transport
        # Set by each call, read by the tracing code. None when not given
        self.last_usage: Usage | None = None

    def complete(self, messages: list[Message]) -> str:
        self.last_usage = None
        try:
            with httpx.Client(
                transport=self._transport, timeout=TIMEOUT_SECONDS
            ) as client:
                response = client.post(
                    self.url,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"model": self.model, "messages": messages, **self.extra},
                )
        except httpx.HTTPError as error:
            raise ProviderError(f"request failed: {type(error).__name__}") from error
        if response.status_code == 429:
            raise ProviderError(self._rate_limited(response))
        if response.status_code != 200:
            raise ProviderError(f"{self.label} returned HTTP {response.status_code}")
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, LookupError, TypeError) as error:
            raise ProviderError(f"{self.label} reply had no message") from error
        self.last_usage = _usage(body)
        if not isinstance(content, str):
            raise ProviderError(f"{self.label} reply had no message")
        return content

    def _rate_limited(self, response: httpx.Response) -> str:
        message = f"{self.label} rate limit reached (HTTP 429): wait and run again"
        wait = response.headers.get("retry-after", "")
        # Digits only: a header is outside text and must not reach the output as is
        if wait.isascii() and wait.isdigit() and len(wait) <= 5:
            message += f" in about {wait} seconds"
        return message


class OpenRouterProvider(ChatProvider):
    url = OPENROUTER_URL
    label = "OpenRouter"

    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        _check_key("OPENROUTER_API_KEY", api_key)
        # Free models only, so that a typo in .env can never cost money
        if not (model.endswith(":free") or model == "openrouter/free"):
            raise ProviderError("OPENROUTER_MODEL must be a free model (ends in :free)")
        super().__init__(api_key, model, transport)


class GroqProvider(ChatProvider):
    """Groq's API. Free use is a feature of the account's plan, not of the model."""

    url = GROQ_URL
    label = "Groq"
    # JSON mode: the service only returns text that is a valid JSON object
    extra: ClassVar[dict[str, object]] = {
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }

    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        _check_key("GROQ_API_KEY", api_key)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}", model):
            raise ProviderError("GROQ_MODEL is not set or has invalid characters")
        super().__init__(api_key, model, transport)


class BedrockProvider:
    """A model on Amazon Bedrock (Amazon Nova by default), through the Converse API.

    Credentials are never read from files here: boto3 takes the short-lived keys of
    an AWS SSO profile (`aws sso login --profile pipeline-medic`). Converse has no
    JSON-only switch, so the prompt asks for JSON and `parse_reply` checks it.
    """

    label = "Bedrock"

    def __init__(
        self,
        model: str,
        region: str = DEFAULT_BEDROCK_REGION,
        profile: str | None = DEFAULT_BEDROCK_PROFILE,
        client: Any = None,
    ) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", model):
            raise ProviderError("BEDROCK_MODEL_ID is not set or has invalid characters")
        if not re.fullmatch(r"[a-z]{2}(-[a-z]+)+-\d", region):
            raise ProviderError("AWS_REGION is not a valid region name")
        # None means "no profile": in AWS the runtime's IAM role gives the credentials
        if profile is not None and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", profile
        ):
            raise ProviderError("AWS_PROFILE has invalid characters")
        self.model = model
        self._region = region
        self._profile = profile
        self._client = client
        self.last_usage: Usage | None = None

    def _runtime(self) -> Any:
        if self._client is None:
            self._client = _bedrock_client(self._profile, self._region)
        return self._client

    def complete(self, messages: list[Message]) -> str:
        self.last_usage = None
        system = [{"text": m["content"]} for m in messages if m["role"] == "system"]
        turns = [
            {"role": m["role"], "content": [{"text": m["content"]}]}
            for m in messages
            if m["role"] != "system"
        ]
        request: dict[str, Any] = {
            "modelId": self.model,
            "messages": turns,
            "inferenceConfig": {"temperature": 0, "maxTokens": BEDROCK_MAX_TOKENS},
        }
        if system:
            request["system"] = system
        body = self._call(request)
        self.last_usage = _bedrock_usage(body)
        return _bedrock_text(body)

    def _call(self, request: dict[str, Any]) -> Any:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return self._runtime().converse(**request)
        except ClientError as error:
            raise ProviderError(_client_error_text(error)) from error
        except BotoCoreError as error:
            raise ProviderError(_aws_failure_text(error, self._profile)) from error


def _bedrock_client(profile: str | None, region: str) -> Any:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError

    # One try per call: a retry inside boto3 would be a call the cap never counted
    config = Config(
        retries={"max_attempts": 1, "mode": "standard"},
        connect_timeout=10,
        read_timeout=TIMEOUT_SECONDS,
    )
    try:
        session = boto3.Session(profile_name=profile, region_name=region)
        return session.client("bedrock-runtime", config=config)
    except BotoCoreError as error:
        raise ProviderError(_aws_failure_text(error, profile)) from error


def _client_error_text(error: Exception) -> str:
    # The error code only: the message can hold account ids or ARNs
    code = str(getattr(error, "response", {}).get("Error", {}).get("Code", ""))
    code = code if re.fullmatch(r"[A-Za-z]{1,60}", code) else "unknown"
    if code in ("ThrottlingException", "TooManyRequestsException"):
        return "Bedrock rate limit reached (throttled): wait and run again"
    if code == "AccessDeniedException":
        return (
            "Bedrock access denied: check the profile's permissions, the one-time "
            "use case form and that the model's agreement is active"
        )
    return f"Bedrock returned {code}"


def _aws_failure_text(error: Exception, profile: str | None) -> str:
    name = type(error).__name__
    if profile is None:
        return f"request to Bedrock failed: {name} (check the runtime role)"
    # An expired SSO login is the usual cause and has a one-line fix
    if name in ("TokenRetrievalError", "NoCredentialsError", "SSOTokenLoadError"):
        return f"AWS credentials are missing or expired: run aws sso login --profile {profile}"
    if name == "ProfileNotFound":
        return f"AWS profile {profile} was not found"
    return f"request to Bedrock failed: {name}"


def _bedrock_text(body: object) -> str:
    try:
        parts = body["output"]["message"]["content"]  # type: ignore[index]
        texts = [part["text"] for part in parts if "text" in part]
    except (LookupError, TypeError) as error:
        raise ProviderError("Bedrock reply had no message") from error
    if not texts or not all(isinstance(t, str) for t in texts):
        raise ProviderError("Bedrock reply had no message")
    return "".join(texts)


def _bedrock_usage(body: object) -> Usage | None:
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("inputTokens"), usage.get("outputTokens")
    if all(type(n) is int and n >= 0 for n in (prompt, completion)):
        return Usage(prompt, completion)
    return None


def _bedrock_profile(settings: Mapping[str, str | None]) -> str | None:
    """The laptop's SSO profile, unless running in AWS, where the role is used (D57)."""
    named = (settings.get("AWS_PROFILE") or "").strip()
    if (settings.get("AGENT_RUNTIME") or "").strip().lower() == "cloud":
        return named or None
    return named or DEFAULT_BEDROCK_PROFILE


def build_provider(settings: Mapping[str, str | None]) -> Provider:
    """The switch: one setting decides which class does the work."""
    name = (settings.get("LLM_PROVIDER") or "mock").strip().lower()
    if name == "mock":
        return MockProvider()
    if name == "openrouter":
        return OpenRouterProvider(
            api_key=(settings.get("OPENROUTER_API_KEY") or "").strip(),
            model=(settings.get("OPENROUTER_MODEL") or "").strip(),
        )
    if name == "groq":
        return GroqProvider(
            api_key=(settings.get("GROQ_API_KEY") or "").strip(),
            model=(settings.get("GROQ_MODEL") or "").strip(),
        )
    if name == "bedrock":
        return BedrockProvider(
            model=(settings.get("BEDROCK_MODEL_ID") or "").strip()
            or DEFAULT_BEDROCK_MODEL,
            region=(settings.get("AWS_REGION") or "").strip() or DEFAULT_BEDROCK_REGION,
            profile=_bedrock_profile(settings),
        )
    raise ProviderError("LLM_PROVIDER must be mock, openrouter, groq or bedrock")
