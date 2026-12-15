"""Plain structured logs: one JSON object per line on standard output."""

import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from mcp_server.audit import AuditLog

from agent.runtime.scrub import Scrubber

logger = logging.getLogger("agent.runtime")
_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", None, None)))


class JsonFormatter(logging.Formatter):
    def __init__(self, scrub: Scrubber) -> None:
        super().__init__()
        self._scrub = scrub

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            **{k: v for k, v in vars(record).items() if k not in _RESERVED},
        }
        # Never the traceback text: it can hold what a library echoed
        return self._scrub(json.dumps(entry, default=str))


def setup(scrub: Scrubber) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(scrub))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # The MCP library logs every refused call, httpx every address
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    logging.getLogger("httpx").setLevel(logging.WARNING)


class LogAudit(AuditLog):
    """Tool calls go to the log, which is the audit trail in the cloud."""

    def __init__(self) -> None:
        super().__init__(Path("/dev/null"))

    def record(self, tool: str, arguments: dict[str, object]) -> None:
        logger.info("tool call", extra={"audit": self.entry(tool, arguments)})
