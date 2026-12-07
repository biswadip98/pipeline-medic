"""The agent must never be able to read the eval files: they hold the answer key."""

import json
import shutil
from pathlib import Path

import pytest
from agent.evidence import EvidenceError, call_tool, collect
from agent.flow import build_prompt
from agent.rag.chunks import load_chunks
from agent.rag.search import index
from agent.rag.store import MemoryStore
from evals.fake_github import SnapshotGitHub
from helpers.agent_flow import WordEmbedder
from mcp_server.access import PROJECT_ROOT, AccessDenied, Allowlist
from mcp_server.audit import AuditLog
from mcp_server.server import build_server

from evals.cases import CASES, ROOT, load_case


@pytest.fixture
def allowlist(tmp_path: Path) -> Allowlist:
    (tmp_path / "shoplite").mkdir()
    return Allowlist(tmp_path / "shoplite")


def eval_files() -> list[Path]:
    return [p for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]


def test_there_are_eval_files_to_protect() -> None:
    names = {p.name for p in eval_files()}
    assert {"case.json", "baseline.json", "log.txt"} <= names


def test_no_eval_file_is_on_the_allowlist(allowlist: Allowlist) -> None:
    for path in eval_files():
        with pytest.raises(AccessDenied):
            allowlist.resolve(path)


def test_the_allowlist_roots_do_not_contain_evals(allowlist: Allowlist) -> None:
    for root in allowlist.roots:
        assert not ROOT.is_relative_to(root)
        assert not root.is_relative_to(ROOT)


def test_a_shoplite_folder_inside_evals_is_refused() -> None:
    # A wrong SHOPLITE_DIR must not open up the eval snapshots
    with pytest.raises(AccessDenied):
        Allowlist(next(CASES.iterdir()) / "snapshot")


def test_a_link_from_shoplite_into_evals_is_refused(
    tmp_path: Path, allowlist: Allowlist
) -> None:
    (allowlist.shoplite / "link").symlink_to(ROOT)
    with pytest.raises(AccessDenied):
        allowlist.resolve(allowlist.shoplite / "link" / "baseline.json")


def test_the_search_index_holds_runbooks_only(allowlist: Allowlist) -> None:
    ids = {chunk.runbook_id for chunk in load_chunks(allowlist)}
    assert ids and all(i.startswith("RB-") for i in ids)
    store = MemoryStore()
    index(allowlist, WordEmbedder(), store)
    text = " ".join(chunk.text for chunk, _ in store.rows)
    assert "expected_outcome" not in text and '"runbook"' not in text


def test_the_read_tool_refuses_the_eval_folder(tmp_path: Path) -> None:
    case = load_case(CASES / "py-lint")
    (tmp_path / "shoplite").mkdir()
    server = build_server(
        Allowlist(tmp_path / "shoplite"),
        SnapshotGitHub(case),
        AuditLog(tmp_path / "audit.jsonl"),
    )
    for path in ("../pipeline-medic/evals/baseline.json", str(ROOT / "baseline.json")):
        with pytest.raises(EvidenceError):
            call_tool(server, "read_file", path=path)
        with pytest.raises(EvidenceError):
            call_tool(server, "read_file", path=path, pr_number=case.pr)


def test_the_prompt_never_holds_the_answer_key(tmp_path: Path) -> None:
    canary = "CANARY-7f3a-ANSWER-KEY"
    folder = tmp_path / "case"
    shutil.copytree(CASES / "py-lint", folder)
    key = json.loads((folder / "case.json").read_text())
    key["note"] = canary
    (folder / "case.json").write_text(json.dumps(key))
    case = load_case(folder)
    (tmp_path / "shoplite").mkdir()
    allowlist = Allowlist(tmp_path / "shoplite")
    server = build_server(
        allowlist, SnapshotGitHub(case), AuditLog(tmp_path / "audit.jsonl")
    )
    prompt = build_prompt(collect(server, case.pr), "RB-003", "runbook text")
    assert "unused" in prompt.lower() or "F401" in prompt  # the real evidence is there
    assert canary not in prompt
    assert "expected" not in prompt.lower().split("=== failed ci logs")[0]
    assert str(PROJECT_ROOT) not in prompt
