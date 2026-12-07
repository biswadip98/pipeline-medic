"""A GitHub that answers about one saved PR, from the files of a case.

It only has `get`, like the real reader the MCP tools are given. The agent sees
the PR, the log and the files, and nothing else of this folder.
"""

import base64
import json
from pathlib import Path

from evals.cases import Case

RUN_ID = 5
JOB_ID = 9


class SnapshotGitHub:
    def __init__(self, case: Case) -> None:
        self.case = case

    def get(self, repo: str, path: str, *, raw: bool = False) -> str:
        case = self.case
        if raw:
            return case.log
        if path.startswith("contents/"):
            return self._file(path.removeprefix("contents/").split("?")[0])
        if "/files?" in path:
            page = path.split("page=")[-1]
            return json.dumps(
                [_changed(*c) for c in case.changed_files] if page == "1" else []
            )
        if path.startswith("pulls/"):
            head = {"sha": case.head_sha, "repo": {"full_name": repo}}
            return json.dumps({"head": head})
        if path.startswith("actions/runs?"):
            run = {
                "id": RUN_ID,
                "workflow_id": 1,
                "run_number": 1,
                "conclusion": "failure",
            }
            return json.dumps({"workflow_runs": [run]})
        step = {"name": case.failed_step, "conclusion": "failure"}
        job = {"id": JOB_ID, "name": case.job, "conclusion": "failure", "steps": [step]}
        return json.dumps({"jobs": [job]})

    def _file(self, name: str) -> str:
        found = (self.case.snapshot / name).resolve()
        # A path is data from the model: it must stay inside the snapshot
        if (
            not found.is_relative_to(self.case.snapshot.resolve())
            or not found.is_file()
        ):
            return "[]"
        data = found.read_bytes()
        content = base64.b64encode(data).decode()
        return json.dumps({"type": "file", "size": len(data), "content": content})


def _changed(status: str, filename: str) -> dict[str, str]:
    return {"status": status, "filename": filename}


def snapshot_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())
