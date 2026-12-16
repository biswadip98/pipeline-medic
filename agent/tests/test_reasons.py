from agent.proposal import Proposal, escalation
from agent.reasons import REASONS, valid_code


def test_unknown_or_odd_codes_become_unknown() -> None:
    assert valid_code("no_match") == "no_match"
    for odd in ("made_up", None, 5, ["cap"], ""):
        assert valid_code(odd) == "unknown"


def test_the_code_stays_out_of_what_the_model_must_write() -> None:
    made = escalation("why", "cap")
    assert (
        "code" not in made.model_dump()
        and "code" not in Proposal.model_json_schema()["properties"]
    )
    assert made.code == "cap" and made.code in REASONS
