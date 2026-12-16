"""The whole flow on the saved logs: real MCP server, fake GitHub, no network."""

import json
from pathlib import Path

import pytest
from agent.budget import CallLedger
from agent.evidence import call_tool
from agent.flaky import MESSAGE, looks_flaky
from agent.flow import Deps, diagnose
from agent.memory.model import MemoryItem
from agent.memory.recall import PastIncident
from agent.memory.recall import recall as real_recall
from agent.propose import ask
from agent.providers import MockProvider
from helpers.agent_flow import (
    FIX,
    MAIN,
    SHA,
    FakeGitHub,
    Scripted,
    edit,
    saved,
)
from helpers.chaos_logs import EXPECTED, load
from mcp_server.access import Allowlist
from mcp_server.audit import AuditLog
from mcp_server.server import build_server

from agent import cli


@pytest.mark.parametrize(("scenario", "expected"), EXPECTED.items())
def test_every_saved_log_with_the_mock_provider(
    run, scenario: str, expected: str
) -> None:
    state = run(scenario)
    assert state["outcome"] == "escalated"
    record = saved(state)
    assert record["pr"] == 8 and state["saved"].name.startswith("8-")
    if scenario == "flaky-test":
        assert state["reason"] == MESSAGE
    elif expected == "NO_MATCH":
        assert "NO_MATCH" in state["reason"] and record["proposal"] is None
    else:
        # A match goes to the model, and the mock one hands it back
        assert "mock provider" in state["reason"]
        assert record["runbook_id"] is not None


def test_only_the_flaky_log_looks_flaky() -> None:
    assert [name for name in EXPECTED if looks_flaky(load(name))] == ["flaky-test"]


@pytest.mark.parametrize("scenario", ["flaky-test", "workflow-bad-action"])
def test_the_model_is_not_asked_without_a_runbook(run, scenario: str) -> None:
    model = Scripted()
    run(scenario, model)
    assert model.asked == []


def test_a_good_fix_is_proposed(run, tmp_path: Path) -> None:
    model = Scripted()
    state = run(model=model)
    assert state["outcome"] == "proposed", state["reason"]
    record = saved(state)
    assert record["proposal"]["fix_diff"] == FIX and record["files_read"] == [MAIN]
    prompt = model.asked[0][1]["content"]
    assert "=== runbook RB-003" in prompt and "## Do NOT" in prompt
    assert "F401" in prompt and "import os" in prompt
    audit = (tmp_path / "audit.jsonl").read_text().splitlines()
    assert {json.loads(line)["tool"] for line in audit} == {
        "get_failed_run_logs",
        "get_pr_changed_files",
        "get_pr_head_commit",
        "read_file",
    }


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"runbook_id": "RB-002"}, "runbook must be RB-003"),
        ({"fix_diff": FIX + "\n" * 50}, "longer than 50"),
        ({"fix_diff": "please fix it\n"}, "not a diff"),
        (
            {"fix_diff": edit(".github/workflows/catalog.yml")},
            "never touch .github",
        ),
        (
            {"fix_diff": edit("services/catalog/.github/x.yml")},
            "never touch .github",
        ),
        ({"fix_diff": edit("README.md"), "files_changed": ["README.md"]}, "services/"),
        ({"fix_diff": edit("README.md")}, "services/"),
        ({"files_changed": ["services/catalog/other.py"]}, "does not match"),
        (
            {"fix_diff": FIX.replace("from fastapi import FastAPI", "import sys")},
            "does not apply",
        ),
        (
            {"fix_diff": edit("services/x.py"), "files_changed": ["services/x.py"]},
            "cannot read",
        ),
        (
            {"fix_diff": f"--- /dev/null\n+++ b/{MAIN}\n@@ -0,0 +1 @@\n+x\n"},
            "may only edit",
        ),
        (
            {
                "fix_diff": f"diff --git a/{MAIN} b/{MAIN}\n"
                "old mode 100644\nnew mode 100755\n"
            },
            "may only edit",
        ),
        ({"fix_diff": FIX + "+# [REDACTED]\n"}, "redacted value"),
    ],
)
def test_the_guardrail_rejects(run, changes: dict, why: str) -> None:
    state = run(model=Scripted(**changes))
    assert state["outcome"] == "rejected"
    assert why in state["reason"]
    assert saved(state)["guardrail_failures"]


def test_the_head_commit_is_saved_in_every_result(run) -> None:
    for scenario in ("py-lint", "flaky-test", "workflow-bad-action"):
        assert saved(run(scenario))["head_sha"] == SHA
    assert saved(run(model=Scripted()))["head_sha"] == SHA


def test_a_push_during_the_run_rejects_the_fix(run) -> None:
    github = FakeGitHub("py-lint")
    # Lookups: commit, logs, files, one file read, then the fix is checked
    github.pushes_after = 5
    state = run(model=Scripted(), github=github)
    assert state["outcome"] == "rejected" and "new commit" in state["reason"]
    assert saved(state)["head_sha"] == SHA


def test_the_fourth_model_call_for_one_commit_is_never_made(
    run, tmp_path: Path
) -> None:
    ledger = CallLedger(tmp_path / "calls.jsonl")
    bad = Scripted(root_cause="")  # never valid, so each run asks twice
    run(model=bad, ledger=ledger)
    run(model=bad, ledger=ledger)
    assert len(bad.asked) == 3
    state = run(model=bad, ledger=ledger)
    assert state["outcome"] == "escalated" and "incident" in state["reason"]
    assert len(bad.asked) == 3


def test_lockfiles_are_never_written_by_the_model(run) -> None:
    lock = "services/catalog/uv.lock"
    diff = f"--- a/{lock}\n+++ b/{lock}\n@@ -1 +1 @@\n-a\n+b\n"
    state = run(model=Scripted(fix_diff=diff, files_changed=[lock]))
    assert state["outcome"] == "rejected" and "lockfiles" in state["reason"]


def test_the_diff_is_checked_against_the_pr_not_the_local_clone(run) -> None:
    changed = FakeGitHub("py-lint", {MAIN: "print('the PR moved on')\n"})
    state = run(model=Scripted(), github=changed)
    assert "does not apply" in state["reason"]


def test_a_green_pr_is_not_diagnosed(run) -> None:
    github = FakeGitHub("py-lint")
    github.failed = False
    model = Scripted()
    state = run(model=model, github=github)
    assert "No failed CI job" in state["reason"] and model.asked == []


def test_a_broken_search_escalates(run, tmp_path: Path) -> None:
    allowlist = Allowlist(tmp_path / "shoplite")

    def broken(log: str) -> list:
        raise OSError("database is down")

    server = build_server(
        allowlist, FakeGitHub("py-lint"), AuditLog(tmp_path / "a.jsonl")
    )
    deps = Deps(
        server, allowlist, broken, lambda e, i: ask(MockProvider(), e), tmp_path
    )
    assert "make index" in diagnose(8, deps)["reason"]


def test_secrets_and_terminal_codes_from_the_model_are_removed(run) -> None:
    secret = "ghp_" + "Zx9" * 14
    model = Scripted(root_cause=f"\x1b[2J {secret}")
    state = run(model=model)
    assert secret not in state["saved"].read_text()
    text = cli.summary(state)
    assert secret not in text and "\x1b" not in text
    assert "PROPOSED" in text and f"Commit: {SHA}" in text
    assert "Nothing was changed" in text


def test_the_command_line(run, monkeypatch, capsys) -> None:
    state = run()
    monkeypatch.setattr(cli, "build_deps", lambda: None)
    monkeypatch.setattr(cli, "diagnose", lambda pr, deps: state)
    monkeypatch.setattr("sys.argv", ["medic", "diagnose", "--pr", "8"])
    cli.main()
    assert "PR #8: ESCALATED" in capsys.readouterr().out


def test_call_tool_is_the_only_door(run) -> None:
    # The flow imports no GitHub client of its own
    source = Path(call_tool.__code__.co_filename).parent
    for name in ("evidence.py", "flow.py", "guardrail.py"):
        assert "mcp_server.github" not in (source / name).read_text()


# ---- memory of past incidents (D41)


def past(runbook: str = "RB-003", score: float = 0.4) -> PastIncident:
    return PastIncident(
        memory_id="m1",
        score=score,
        incident_id="11111111-1111-4111-8111-111111111111",
        runbook_id=runbook,
        service="catalog",
        text="service: catalog\nfailure:\n  F401 unused import\nrunbook: RB-003",
    )


class Recall:
    def __init__(self, found: list[PastIncident] | Exception) -> None:
        self.found, self.asked = found, []

    def __call__(self, signature: str) -> list[PastIncident]:
        self.asked.append(signature)
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


def test_past_incidents_go_into_the_prompt_as_data_below_the_runbook(run) -> None:
    model, recall = Scripted(), Recall([past(), past(score=0.3)])
    state = run(model=model, recall=recall)
    assert state["outcome"] == "proposed", state["reason"]
    [question] = model.asked
    prompt = question[-1]["content"]
    assert (
        "past similar incidents" in prompt and "the runbook above always wins" in prompt
    )
    assert prompt.index("=== runbook RB-003") < prompt.index("past similar incidents")
    assert "F401 unused import" in prompt and "--- score 0.40" in prompt
    # The search used the failure's signature, not the whole log
    [signature] = recall.asked
    assert "F401" in signature and len(signature.splitlines()) <= 5
    # And the people can see what was recalled
    record = saved(state)
    assert record["signature"] == signature
    assert [p["memory_id"] for p in record["past_incidents"]] == ["m1", "m1"]


def test_without_past_incidents_the_prompt_has_no_such_section(run) -> None:
    model = Scripted()
    run(model=model, recall=Recall([]))
    assert "past similar incidents" not in model.asked[0][-1]["content"]


@pytest.mark.parametrize("scenario", ["flaky-test", "workflow-bad-action"])
def test_memory_is_not_even_asked_when_no_runbook_fits(run, scenario: str) -> None:
    # A strong memory must never turn "no runbook" into a fix: it stays an escalation
    model, recall = Scripted(), Recall([past(score=0.99)])
    state = run(scenario, model, recall=recall)
    assert state["outcome"] == "escalated"
    assert recall.asked == [] and model.asked == []
    assert saved(state)["past_incidents"] == []


def test_the_runbook_wins_over_a_memory_that_names_another_one(run) -> None:
    # The model follows the memory (RB-006); the guardrail holds it to the matched runbook
    model = Scripted(runbook_id="RB-006")
    state = run(model=model, recall=Recall([past(runbook="RB-006", score=0.9)]))
    assert state["outcome"] == "rejected"
    assert "runbook" in state["reason"]


def test_a_failing_memory_does_not_stop_the_diagnosis(run) -> None:
    state = run(model=Scripted(), recall=Recall(RuntimeError("memory is down")))
    assert state["outcome"] == "proposed", state["reason"]
    assert saved(state)["past_incidents"] == []


def test_secrets_in_a_recalled_memory_never_reach_the_prompt_or_the_log(run) -> None:
    secret = "ghp_" + "Zx9" * 14
    model = Scripted()
    leaky = past()
    leaky = PastIncident(**{**leaky.__dict__, "text": f"token {secret}"})

    item = MemoryItem("m9", f"failure: token {secret}", 0.5, {"incident_id": "x"})

    class Fake:
        def search(self, query: str, top_k: int) -> list[MemoryItem]:
            return [item]

    state = run(model=model, recall=lambda sig: real_recall(lambda: Fake(), sig))
    assert secret not in model.asked[0][-1]["content"]
    assert secret not in state["saved"].read_text()


# Every run that does not end in a fix says why, as a code from agent.reasons (D61)
def code_of(state: dict) -> str | None:
    return saved(state)["reason_code"]


def test_a_pr_with_no_failed_run_says_so(run) -> None:
    github = FakeGitHub("py-lint")
    github.failed = False
    state = run(model=Scripted(), github=github)
    assert code_of(state) == "no_failed_run"


def test_flaky_and_unmatched_logs_have_their_own_codes(run) -> None:
    assert code_of(run("flaky-test")) == "flaky"
    assert code_of(run("workflow-bad-action")) == "no_match"


def test_a_model_that_hands_over_has_the_model_code(run) -> None:
    escalating = Scripted(
        runbook_id="none", fix_diff="", files_changed=[], escalate=True
    )
    state = run(model=escalating)
    assert state["outcome"] == "escalated" and code_of(state) == "model_escalated"


def test_a_failing_model_has_the_model_error_code(run) -> None:
    state = run(model=Scripted(root_cause=""))
    assert state["outcome"] == "escalated" and code_of(state) == "model_error"


def test_the_call_limit_has_the_cap_code(run, tmp_path: Path) -> None:
    ledger = CallLedger(tmp_path / "calls.jsonl")
    bad = Scripted(root_cause="")
    for _ in range(2):
        run(model=bad, ledger=ledger)
    assert code_of(run(model=bad, ledger=ledger)) == "cap"


def test_a_rejected_fix_has_the_guardrail_code_and_a_good_one_none(run) -> None:
    rejected = run(model=Scripted(fix_diff=FIX + "+# [REDACTED]\n"))
    assert code_of(rejected) == "guardrail"
    assert code_of(run(model=Scripted())) is None


def test_a_broken_search_has_the_search_code(run, tmp_path: Path) -> None:
    allowlist = Allowlist(tmp_path / "shoplite")

    def broken(log: str) -> list:
        raise OSError("database is down")

    server = build_server(
        allowlist, FakeGitHub("py-lint"), AuditLog(tmp_path / "a.jsonl")
    )
    deps = Deps(
        server, allowlist, broken, lambda e, i: ask(MockProvider(), e), tmp_path
    )
    assert code_of(diagnose(8, deps)) == "search_error"
