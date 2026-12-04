import pytest
from agent.proposal import Proposal, escalation
from pydantic import ValidationError

FIX = {
    "root_cause": "unused import",
    "runbook_id": "RB-003",
    "fix_diff": "--- a/x\n+++ b/x\n",
    "files_changed": ["x"],
    "confidence": 0.9,
    "escalate": False,
    "reason": "matches the runbook",
}


def test_a_fix_and_an_escalation_are_valid() -> None:
    assert Proposal.model_validate(FIX).runbook_id == "RB-003"
    assert escalation("why").escalate


@pytest.mark.parametrize(
    "change",
    [
        {"confidence": 1.5},
        {"confidence": -0.1},
        {"confidence": "0.5"},
        {"escalate": "false"},
        {"runbook_id": "RB-3"},
        {"runbook_id": "none"},
        {"escalate": True},
        {"fix_diff": ""},
        {"files_changed": []},
        {"reason": ""},
        {"extra": 1},
    ],
)
def test_bad_proposals_are_rejected(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Proposal.model_validate(FIX | change)
