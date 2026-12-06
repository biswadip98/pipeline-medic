"""The memory text is made here, by our code, from facts we already hold.

No model writes it: a model could be talked into saving something false, and a
memory is read back into later prompts. Everything is redacted before it is kept.
"""

import re

from mcp_server.redact import redact

SIGNATURE_LINES = 5
LINE_MAX = 200
SUMMARY_LINES = 4
SUMMARY_LINE_MAX = 120

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_TIME = re.compile(r"^\s*\d{4}-\d{2}-\d{2}T[\d:.]+Z\s*")
_TELLING = re.compile(
    r"error|failed|failure|not found|no module|cannot|exception|denied|missing"
    r"|undefined|not set|unresolved|invalid|exit code|unused|unable|refused|timed out"
    r"|expected|mismatch|\b[A-Z]{1,3}\d{3,4}\b",
    re.IGNORECASE,
)
_SERVICE = re.compile(r"^services/([^/]+)/")


def failure_signature(logs: str) -> str:
    """The few lines that say what went wrong, without times, redacted.

    Used as the search query and stored in the memory, so a repeat of the same
    failure looks alike however long the rest of the log is.
    """
    lines = []
    for raw in logs.splitlines():
        line = _TIME.sub("", _ANSI.sub("", raw)).strip()
        if line and not line.startswith(("=== job:", "##[group]", "##[endgroup]")):
            lines.append(line[:LINE_MAX])
    telling = list(dict.fromkeys(line for line in lines if _TELLING.search(line)))
    return redact("\n".join((telling or lines)[-SIGNATURE_LINES:]))


def service_of(files: list[str]) -> str:
    for path in files:
        found = _SERVICE.match(path)
        if found:
            return found.group(1)
    return "unknown"


def fix_summary(diff: str) -> str:
    """Line counts and the first changed lines of the approved diff."""
    changed = [
        line
        for line in diff.splitlines()
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    added = sum(1 for line in changed if line.startswith("+"))
    removed = len(changed) - added
    shown = ", ".join(
        f"`{line[:SUMMARY_LINE_MAX]}`" for line in changed[:SUMMARY_LINES]
    )
    more = (
        f" (+{len(changed) - SUMMARY_LINES} more)"
        if len(changed) > SUMMARY_LINES
        else ""
    )
    return f"+{added}/-{removed} lines: {shown}{more}" if shown else "no changed lines"


def memory_text(
    *,
    incident_id: str,
    signature: str,
    runbook_id: str | None,
    files: list[str],
    diff: str,
    approver: str,
) -> str:
    text = "\n".join(
        [
            f"service: {service_of(files)}",
            "failure:",
            *(f"  {line}" for line in signature.splitlines()),
            f"runbook: {runbook_id or 'none'}",
            f"files changed: {', '.join(files) or 'none'}",
            f"fix: {fix_summary(diff)}",
            f"approved by: {approver}",
            f"incident: {incident_id}",
        ]
    )
    return redact(text)
