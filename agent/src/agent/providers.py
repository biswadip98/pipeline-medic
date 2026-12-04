"""Where the answer comes from. LLM_PROVIDER picks one."""

from collections.abc import Mapping
from typing import Protocol

import httpx

from agent.proposal import escalation

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
TIMEOUT_SECONDS = 60.0

Message = dict[str, str]


class ProviderError(Exception):
    """The provider cannot answer. The text must never contain a secret."""


class Provider(Protocol):
    def complete(self, messages: list[Message]) -> str:
        """Send the conversation and return the model's reply as text."""
        ...


class MockProvider:
    """A fixed answer, with no network. Used by default and in tests."""

    def complete(self, messages: list[Message]) -> str:
        return escalation("mock provider: no model was asked").model_dump_json()


class OpenRouterProvider:
    def __init__(
        self,
        api_key: str,
        model: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ProviderError("OPENROUTER_API_KEY is not set")
        # A stray space or newline would end up in an HTTP header
        if not (api_key.isascii() and api_key.isprintable() and " " not in api_key):
            raise ProviderError("OPENROUTER_API_KEY has invalid characters")
        # Free models only, so that a typo in .env can never cost money
        if not (model.endswith(":free") or model == "openrouter/free"):
            raise ProviderError("OPENROUTER_MODEL must be a free model (ends in :free)")
        self._api_key = api_key
        self.model = model
        self._transport = transport

    def complete(self, messages: list[Message]) -> str:
        try:
            with httpx.Client(
                transport=self._transport, timeout=TIMEOUT_SECONDS
            ) as client:
                response = client.post(
                    OPENROUTER_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"model": self.model, "messages": messages},
                )
        except httpx.HTTPError as error:
            raise ProviderError(f"request failed: {type(error).__name__}") from error
        if response.status_code != 200:
            raise ProviderError(f"OpenRouter returned HTTP {response.status_code}")
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, LookupError, TypeError) as error:
            raise ProviderError("OpenRouter reply had no message") from error
        if not isinstance(content, str):
            raise ProviderError("OpenRouter reply had no message")
        return content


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
    raise ProviderError("LLM_PROVIDER must be mock or openrouter")
