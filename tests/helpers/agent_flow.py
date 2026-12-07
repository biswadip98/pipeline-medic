"""The agent flow on saved chaos logs: a fake GitHub, a scripted model and a runner."""

import base64
import hashlib
import json
from pathlib import Path

import pytest
from agent.budget import CallLedger
from agent.flow import Deps, State, diagnose
from agent.propose import ask
from agent.providers import Message, MockProvider
from agent.rag.search import index, search
from agent.rag.store import MemoryStore
from mcp_server.access import SHOPLITE_REPO, Allowlist
from mcp_server.audit import AuditLog
from mcp_server.server import build_server

from helpers.chaos_logs import FOLDER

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


def edit(path: str) -> str:
    return FIX.replace(MAIN, path)


class WordEmbedder:
    """Counts words into 64 slots. Crude, but enough to test the plumbing."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * 64
            for word in text.lower().split():
                vector[hashlib.sha256(word.encode()).digest()[0] % 64] += 1
            length = sum(v * v for v in vector) ** 0.5 or 1.0
            vectors.append([v / length for v in vector])
        return vectors
