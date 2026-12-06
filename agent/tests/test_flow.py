"""The whole flow on the saved logs: real MCP server, fake GitHub, no network."""

import base64
import json
from pathlib import Path

import pytest
from agent.budget import CallLedger
from agent.evidence import call_tool
from agent.flaky import MESSAGE, looks_flaky
from agent.flow import Deps, State, diagnose
from agent.memory.model import MemoryItem
from agent.memory.recall import PastIncident
from agent.memory.recall import recall as real_recall
from agent.propose import ask
from agent.providers import Message, MockProvider
from agent.rag.search import index, search
from agent.rag.store import MemoryStore
from chaos_logs import EXPECTED, FOLDER, load
from mcp_server.access import SHOPLITE_REPO, Allowlist
from mcp_server.audit import AuditLog
from mcp_server.server import build_server
from test_rag import WordEmbedder

from agent import cli

SHA = "0123456789abcdef" * 2 + "01234567"
NEW_SHA = "f" * 40
MAIN = "services/catalog/app/main.py"
CODE = "import os\n\nfrom fastapi import FastAPI\n\napp = FastAPI()\n"
FIX = f"""--- a/{MAIN}
+++ b/{MAIN}
@@ -1,3 +1,1 @@
-import os
-
 from fastapi import FastAPI
"""


class FakeGitHub:
    """One failed PR, answered from memory. It has no way to write."""

    def __init__(self, scenario: str, files: dict[str, str] | None = None) -> None:
        self.log = (FOLDER / f"{scenario}.log").read_text(encoding="utf-8")
        self.files = {MAIN: CODE} if files is None else files
        self.failed = True
        self.pushes_after = 10**9  # PR lookups before a new commit arrives
        self.lookups = 0

    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        assert repo == SHOPLITE_REPO
        if raw:
            return self.log
        if path.startswith("contents/"):
            name = path.removeprefix("contents/").split("?")[0]
            if name not in self.files:
                return "[]"
            data = self.files[name].encode()
            content = base64.b64encode(data).decode()
            return json.dumps({"type": "file", "size": len(data), "content": content})
        if "/files?" in path:
            return json.dumps([{"status": "modified", "filename": MAIN}])
        if path.startswith("pulls/"):
            self.lookups += 1
            sha = SHA if self.lookups <= self.pushes_after else NEW_SHA
            head = {"sha": sha, "repo": {"full_name": SHOPLITE_REPO}}
            return json.dumps({"head": head})
        conclusion = "failure" if self.failed else "success"
        if path.startswith("actions/runs?"):
            run = {"id": 5, "workflow_id": 1, "run_number": 1, "conclusion": conclusion}
            return json.dumps({"workflow_runs": [run]})
        job = {"id": 9, "name": "ci", "conclusion": "failure", "steps": []}
        return json.dumps({"jobs": [job]})


class Scripted:
    """A model that always gives one answer, and remembers what it was asked."""

    def __init__(self, **changes: object) -> None:
        answer = {
            "root_cause": "unused import",
            "runbook_id": "RB-003",
            "fix_diff": FIX,
            "files_changed": [MAIN],
            "confidence": 0.9,
            "escalate": False,
            "reason": "ruff F401",
        }
        self.reply = json.dumps(answer | changes)
        self.asked: list[list[Message]] = []

    def complete(self, messages: list[Message]) -> str:
        self.asked.append(messages)
        return self.reply


@pytest.fixture
def run(tmp_path: Path):
    (tmp_path / "shoplite").mkdir()
    allowlist = Allowlist(tmp_path / "shoplite")
    store = MemoryStore()
    index(allowlist, WordEmbedder(), store)

    def go(
        scenario: str = "py-lint",
        model: object = None,
        github: FakeGitHub | None = None,
        ledger: CallLedger | None = None,
        recall: object = None,
    ) -> State:
        provider = model or MockProvider()
        audit = AuditLog(tmp_path / "audit.jsonl")
        server = build_server(allowlist, github or FakeGitHub(scenario), audit)
        deps = Deps(
            server=server,
            allowlist=allowlist,
            search=lambda log: search(log, WordEmbedder(), store),
            propose=lambda evidence, incident: ask(
                ledger.wrap(provider, incident) if ledger else provider, evidence
            ),
            log_dir=tmp_path / "proposals",
            **({"recall": recall} if recall else {}),
        )
        return diagnose(8, deps)

    return go


def saved(state: State) -> dict:
    return json.loads(state["saved"].read_text())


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


def edit(path: str) -> str:
    return FIX.replace(MAIN, path)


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
