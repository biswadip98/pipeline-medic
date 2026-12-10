"""Where the answer comes from. LLM_PROVIDER picks one."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar, Protocol

import httpx

from agent.proposal import escalation

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT_SECONDS = 60.0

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
    raise ProviderError("LLM_PROVIDER must be mock, openrouter or groq")
