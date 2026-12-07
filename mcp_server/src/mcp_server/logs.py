"""Cut a job log down to the failing step and the lines around it."""

import re

from mcp_server.redact import redact, redact_key_blocks, strip_invisible

CONTEXT_LINES = 50
MAX_LINES = 300
MAX_LINE_LENGTH = 1000
# Cut before redacting, so that one huge line cannot make redaction slow. Far above
# the length we keep, so that a secret at the start of a line is still seen whole
MAX_RAW_LINE_LENGTH = 20_000
# A real job log is a few megabytes at most. Beyond this the log is cut from the
# front (the end explains the failure) before any work is done on it
MAX_RAW_LOG_LENGTH = 50_000_000

# When the failing step is longer than MAX_LINES, these decide what is kept
HEAD_LINES = 20  # how the step started
TAIL_LINES = 100  # how it ended
SYMPTOM_CONTEXT = 3  # lines kept around each line that looks like an error
SKIPPED = "... ({count} lines skipped) ..."

_TIMESTAMP = re.compile(r"^﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?")
_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x08\x0b-\x1f\x7f]")
_SYMPTOM = re.compile(
    r"error|fail|exception|traceback|exit code|fatal|cannot|can't|not found|denied|no such"
    r"|undefined|unresolved|conflict|assert|^E {3}",
    re.IGNORECASE,
)
_DIGITS = re.compile(r"\d+")


def clean(log: str) -> str:
    """Drop timestamps and terminal colour codes."""
    return "\n".join(_clean_lines(log))


def _clean_lines(log: str) -> list[str]:
    lines = (
        _TIMESTAMP.sub("", line[:MAX_RAW_LINE_LENGTH]) for line in log.splitlines()
    )
    return [_ESCAPES.sub("", line) for line in lines]


def _collapse(lines: list[str]) -> list[str]:
    """Runs of lines that differ only in their numbers (a progress bar, a flood)
    become the first one of the run."""
    kept: list[str] = []
    previous = None
    for line in lines:
        key = _DIGITS.sub("#", line)
        if key != previous:
            kept.append(line)
        previous = key
    return kept


def _condense(part: list[str]) -> list[str]:
    """Shorten a step that is too long, keeping what explains the failure: how it
    started, how it ended and the lines around anything that looks like an error.
    Looks at the whole step, so lines of noise cannot push the evidence out."""
    part = _collapse(part)
    if len(part) <= MAX_LINES:
        return part
    count = len(part)
    chosen = set(range(HEAD_LINES)) | set(range(count - TAIL_LINES, count))
    blocks = [
        range(max(0, i - SYMPTOM_CONTEXT), min(count, i + SYMPTOM_CONTEXT + 1))
        for i in range(HEAD_LINES, count - TAIL_LINES)
        if _SYMPTOM.search(part[i])
    ]
    # First one, last one, second one...: noise at one end cannot use up the room
    for block in _alternate(blocks):
        if len(chosen | set(block)) > MAX_LINES:
            break
        chosen |= set(block)
    kept: list[str] = []
    last = -1
    for i in sorted(chosen):
        if i > last + 1:
            kept.append(SKIPPED.format(count=i - last - 1))
        kept.append(part[i])
        last = i
    return kept


def _alternate(blocks: list[range]) -> list[range]:
    ordered: list[range] = []
    low, high = 0, len(blocks) - 1
    while low <= high:
        ordered.append(blocks[low])
        if low != high:
            ordered.append(blocks[high])
        low, high = low + 1, high - 1
    return ordered


def failing_part(log: str) -> str:
    # The whole log is searched, but only the part that is kept is redacted: that is
    # why key blocks, the one secret that spans lines, are hidden first
    log = redact_key_blocks(strip_invisible(log[-MAX_RAW_LOG_LENGTH:]))
    lines = _clean_lines(log)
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
        part = _condense(lines[max(0, step - CONTEXT_LINES) : end + 1])
    # Redact after cutting, all kept lines together (a value can sit on the line
    # after its name). Lines are cut to twice the kept length first, so that the
    # work is bounded, and a secret that starts early in a line is still seen
    text = "\n".join(line[: 2 * MAX_LINE_LENGTH] for line in part)
    return "\n".join(line[:MAX_LINE_LENGTH] for line in redact(text).split("\n"))
