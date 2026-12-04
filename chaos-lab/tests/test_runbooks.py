import re

import pytest
from chaos.scenarios import SCENARIOS_DIR, load_all

RUNBOOKS = sorted((SCENARIOS_DIR.parents[1] / "runbooks").glob("*.md"))
SECTIONS = [
    "Symptoms",
    "Likely causes",
    "Diagnosis",
    "Safe fix",
    "Do NOT",
    "Escalate when",
]


def test_one_runbook_for_each_scenario_that_has_one() -> None:
    expected = sorted(s.runbook for s in load_all() if s.runbook != "none")
    # Flaky tests and broken workflows get none on purpose: the agent must escalate
    assert [path.name[:6] for path in RUNBOOKS] == expected


@pytest.mark.parametrize("path", RUNBOOKS, ids=lambda p: p.stem)
def test_runbook_shape(path) -> None:
    text = path.read_text()
    assert text.startswith("# ")
    assert f"**ID:** {path.name[:6]}\n" in text
    assert re.findall(r"^## (.+)$", text, re.MULTILINE) == SECTIONS
    assert len(text.splitlines()) < 60
