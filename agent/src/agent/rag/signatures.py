"""Typical log lines, taken from the Symptoms section of each runbook.

A symptom bullet that starts with `code` is a log line. In it, <name> and ...
stand for any text.
"""

import re

_BULLET = re.compile(r"^- `([^`]+)`", re.MULTILINE)
_PLACEHOLDER = re.compile(r"<[^<>]*>|\.\.\.")
# Shorter patterns would match almost any log
MIN_LITERAL = 8


def normalise(line: str) -> str:
    """Tools quote with ', " or `, and pad with spaces: treat them all alike."""
    return " ".join(line.replace('"', "'").replace("`", "'").split())


def signatures(symptoms: str) -> list[re.Pattern[str]]:
    patterns = []
    for example in _BULLET.findall(symptoms):
        parts = _PLACEHOLDER.split(normalise(example))
        if len("".join(parts).strip()) >= MIN_LITERAL:
            patterns.append(re.compile(".*?".join(map(re.escape, parts))))
    return patterns


def appears(patterns: list[re.Pattern[str]], log: str) -> bool:
    lines = [normalise(line) for line in log.splitlines()]
    return any(pattern.search(line) for pattern in patterns for line in lines)
