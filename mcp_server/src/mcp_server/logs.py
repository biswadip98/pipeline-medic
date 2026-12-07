"""Cut a job log down to the failing step and the lines around it."""

import re

from mcp_server.redact import redact

CONTEXT_LINES = 50
MAX_LINES = 300
MAX_LINE_LENGTH = 1000
# Cut before redacting, so that one huge line cannot make redaction slow. Far above
# the length we keep, so that a secret at the start of a line is still seen whole
MAX_RAW_LINE_LENGTH = 20_000
# Only the end of a log explains the failure and we keep 300 lines of it, so a
# log of many megabytes (made so, on purpose) is cut before any work is done on it
MAX_RAW_LOG_LENGTH = 1_000_000

_TIMESTAMP = re.compile(r"^﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x08\x0b-\x1f\x7f]")


def clean(log: str) -> str:
    """Drop timestamps and terminal colour codes."""
    lines = (
        _TIMESTAMP.sub("", line[:MAX_RAW_LINE_LENGTH]) for line in log.splitlines()
    )
    return "\n".join(_ESCAPES.sub("", line) for line in lines)


def failing_part(log: str) -> str:
    # Redact the whole log first: cutting could split a secret, such as a key
    # block, so that its pattern no longer matches
    lines = redact(clean(log[-MAX_RAW_LOG_LENGTH:])).split("\n")
    errors = [i for i, line in enumerate(lines) if line.startswith("##[error]")]
    if not errors:
        part = lines[-CONTEXT_LINES:]
    else:
        # Later steps (cleanup) are noise, so stop where this step gave up
        exits = [i for i in errors if "Process completed with exit code" in lines[i]]
        end = exits[0] if exits else errors[-1]
        step = next(
            (
                i
                for i in range(errors[0], -1, -1)
                if lines[i].startswith("##[group]Run ")
            ),
            0,
        )
        part = lines[max(0, step - CONTEXT_LINES) : end + 1]
    # If it is still long, the end is what explains the failure
    return "\n".join(line[:MAX_LINE_LENGTH] for line in part[-MAX_LINES:])
