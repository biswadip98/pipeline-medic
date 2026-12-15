"""Remove known secrets from text before it leaves the container."""


class Scrubber:
    def __init__(self, *secrets: str) -> None:
        # Very short values would hide ordinary words
        self._secrets = [s for s in secrets if len(s) >= 8]

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[REDACTED]")
        return text
