"""The real agent flow behind the real API: the mock provider, a fake GitHub and a
test database. Only GitHub and the model are replaced."""

import base64
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from agent.flow import Deps, diagnose
from agent.propose import ask
from agent.providers import MockProvider
from agent.rag.search import Match
from backend.app import create_app
from backend.db import connect
from fastapi.testclient import TestClient
from mcp_server.access import SHOPLITE_REPO, Allowlist
from mcp_server.audit import AuditLog
from mcp_server.server import build_server

from backend import store

LOGS = Path(__file__).parents[2] / "agent" / "tests" / "fixtures" / "chaos"
SHA = "0123456789abcdef" * 2 + "01234567"
MAIN = "services/catalog/app/main.py"
CODE = "import os\n\nfrom fastapi import FastAPI\n\napp = FastAPI()\n"
FIX = f"--- a/{MAIN}\n+++ b/{MAIN}\n@@ -1,3 +1,1 @@\n-import os\n-\n from fastapi import FastAPI\n"
LINT = Match("RB-003", "Symptoms", "", 0.9, 0.8, True)


class FakeGitHub:
    """One failed PR from a saved log. It can only be read."""

    def __init__(self, log: str) -> None:
        self.log = (LOGS / f"{log}.log").read_text(encoding="utf-8")

    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        assert repo == SHOPLITE_REPO
        if raw:
            return self.log
        if path.startswith("contents/"):
            data = CODE.encode()
            content = base64.b64encode(data).decode()
            return json.dumps({"type": "file", "size": len(data), "content": content})
        if "/files?" in path:
            return json.dumps([{"status": "modified", "filename": MAIN}])
        if path.startswith("pulls/"):
            head = {"sha": SHA, "repo": {"full_name": SHOPLITE_REPO}}
            return json.dumps({"head": head})
        if path.startswith("actions/runs?"):
            run = {"id": 5, "workflow_id": 1, "run_number": 1, "conclusion": "failure"}
            return json.dumps({"workflow_runs": [run]})
        job = {"id": 9, "name": "ci", "conclusion": "failure", "steps": []}
        return json.dumps({"jobs": [job]})


class Scripted:
    def complete(self, messages: list[dict[str, str]]) -> str:
        answer = {
            "root_cause": "unused import",
            "runbook_id": "RB-003",
            "fix_diff": FIX,
            "files_changed": [MAIN],
            "confidence": 0.9,
            "escalate": False,
            "reason": "ruff F401",
        }
        return json.dumps(answer)


@pytest.fixture
def client_for(database_url: str, tmp_path: Path) -> Callable[..., TestClient]:
    (tmp_path / "shoplite").mkdir()
    allowlist = Allowlist(tmp_path / "shoplite")

    def build(log: str, model: Any, matches: list[Match]) -> TestClient:
        def run_agent(pr_number: int) -> dict[str, Any]:
            server = build_server(
                allowlist, FakeGitHub(log), AuditLog(tmp_path / "mcp.jsonl")
            )
            deps = Deps(
                server=server,
                allowlist=allowlist,
                search=lambda text: matches or "NO_MATCH",
                propose=lambda evidence, incident: ask(model, evidence),
                log_dir=tmp_path / "proposals",
            )
            return diagnose(pr_number, deps)["record"]

        client = TestClient(create_app(database_url, run_agent))
        with connect(database_url) as connection:
            token = store.create_user(connection, "ida", "investigator")
        client.headers["Authorization"] = f"Bearer {token}"
        return client

    return build


def test_the_mock_provider_escalates_and_it_is_stored(
    client_for: Callable[..., TestClient],
) -> None:
    with client_for("py-lint", MockProvider(), [LINT]) as client:
        response = client.post("/incidents", json={"pr_number": 8})
        assert response.status_code == 201
        incident = client.get(f"/incidents/{response.json()['id']}").json()
    assert incident["status"] == "escalated" and incident["head_sha"] == SHA
    assert "mock provider" in incident["reason"]
    [proposal] = incident["proposals"]
    assert proposal["runbook_id"] == "RB-003" and proposal["proposal"]["escalate"]


def test_a_good_fix_passes_the_guardrail_and_is_stored(
    client_for: Callable[..., TestClient],
) -> None:
    with client_for("py-lint", Scripted(), [LINT]) as client:
        incident = client.post("/incidents", json={"pr_number": 8}).json()
        detail = client.get(f"/incidents/{incident['id']}").json()
    assert detail["status"] == "proposed"
    [proposal] = detail["proposals"]
    assert proposal["proposal"]["fix_diff"] == FIX
    assert MAIN in proposal["files_read"]
    assert len(proposal["diff_sha256"]) == 64


def test_a_flaky_test_escalates_without_a_model_call(
    client_for: Callable[..., TestClient],
) -> None:
    with client_for("flaky-test", Scripted(), []) as client:
        incident = client.post("/incidents", json={"pr_number": 4}).json()
    assert incident["status"] == "escalated"
    assert "flaky" in incident["reason"]
