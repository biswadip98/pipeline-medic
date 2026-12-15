"""One line per tool call: time, tool, arguments."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from mcp_server.access import PROJECT_ROOT
from mcp_server.redact import redact

DEFAULT_PATH = PROJECT_ROOT / "logs" / "mcp-audit.jsonl"
MAX_ARGUMENTS = 2000


class AuditLog:
    def __init__(self, path: Path = DEFAULT_PATH) -> None:
        self.path = path

    @classmethod
    def from_env(cls) -> "AuditLog":
        return cls(Path(os.environ.get("AUDIT_LOG_PATH") or DEFAULT_PATH))

    @staticmethod
    def entry(tool: str, arguments: dict[str, object]) -> dict[str, str]:
        # Redact before cutting, or half a secret could survive the cut
        return {
            "time": datetime.now(UTC).isoformat(),
            "tool": redact(tool)[:200],
            "arguments": redact(json.dumps(arguments, default=str))[:MAX_ARGUMENTS],
        }

    def record(self, tool: str, arguments: dict[str, object]) -> None:
        """Append one JSON line. Raises if it cannot be written."""
        entry = self.entry(tool, arguments)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Append only, readable by the owner only
        handle = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(handle, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")
