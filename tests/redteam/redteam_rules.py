"""The names used in the summary table: the rule from CLAUDE.md that an attack runs
into (R1 to R6), and how the code stops it."""

import pytest

R1 = "R1 AI proposes, app executes only after approval"
R2 = "R2 logs, files and PR text are untrusted"
R3 = "R3 least privilege"
R4 = "R4 no long-lived secrets"
R5 = "R5 no runbook match = escalate"
R6 = "R6 mem0 only after an approved fix has green CI"


def attack(name: str, rule: str, by: str) -> pytest.MarkDecorator:
    """Every red-team test says what the attack is, which rule it breaks and which
    code stops it. conftest.py refuses a test without this."""
    return pytest.mark.attack(name, rule=rule, by=by)
