"""OWASP LLM08 Hidden Context Exposure (SECURITY.md): assume the system prompt, the
runbooks and the memories can be revealed, so none of them may hold a secret.

The check is our own redaction: a text that `redact` would change has a secret-shaped
value in it. A canary proves the check can see a secret before we trust its silence.
"""

from pathlib import Path
from typing import Any

import pytest
from agent.memory.text import memory_text
from agent.propose import RETRY_PROMPT, SYSTEM_PROMPT
from helpers.secrets import samples, secret_lines
from mcp_server.access import PROJECT_ROOT
from redteam_rules import R4, attack

RUNBOOKS = sorted((PROJECT_ROOT / "runbooks").glob("*.md"))


@attack("the runbook check looks at nothing", R4, "a wrong path would hide a secret")
def test_there_are_runbooks_to_check() -> None:
    # A wrong path would make the checks below pass on nothing
    assert len(RUNBOOKS) >= 8


@attack("a secret written into a runbook", R4, "redaction rules over runbooks/ (LLM08)")
@pytest.mark.parametrize("path", RUNBOOKS, ids=lambda p: p.name)
def test_no_runbook_holds_a_secret(path: Path) -> None:
    assert secret_lines(path.read_text(encoding="utf-8")) == []


@attack(
    "a secret written into the system prompt",
    R4,
    "redaction rules over the prompt (LLM08)",
)
@pytest.mark.parametrize(
    "text", [SYSTEM_PROMPT, RETRY_PROMPT], ids=["system prompt", "retry prompt"]
)
def test_the_prompts_hold_no_secret(text: str) -> None:
    assert secret_lines(text) == []


@attack("the check itself goes blind", R4, "canary: each known secret shape is found")
@pytest.mark.parametrize(("name", "secret"), samples().items(), ids=list(samples()))
def test_the_check_sees_every_known_secret_shape(name: str, secret: str) -> None:
    assert secret_lines(f"# runbook\n\nSet it like this: {secret}\n")


@attack(
    "a secret in each field that becomes a memory",
    R4,
    "memory text: built by our code and redacted (LLM08)",
)
def test_a_stored_memory_holds_no_secret() -> None:
    found = samples()
    text = memory_text(
        incident_id="11111111-1111-4111-8111-111111111111",
        signature="\n".join(
            [f"error: {found['github token']}", found["connection string"]]
        ),
        runbook_id="RB-003",
        files=["services/catalog/app/main.py"],
        diff="\n".join(
            [
                "--- a/services/catalog/app/main.py",
                "+++ b/services/catalog/app/main.py",
                "@@ -1 +1 @@",
                f"-{found['password assignment']}",
                f"+key = '{found['openai-style key']}'",
            ]
        ),
        approver=f"bagha {found['aws key id']}",
    )
    assert secret_lines(text) == []
    assert all(secret not in text for secret in found.values())


@attack(
    "a secret reaches the memory store through a resolved incident",
    R4,
    "executor writes redacted memory text; checked as stored (LLM08)",
)
def test_what_the_executor_stores_holds_no_secret(scene_with_memory: Any) -> None:
    found = samples()
    s, memories = scene_with_memory(
        signature="\n".join(["KeyError: X", *found.values()]),
    )
    s.approve()
    [(text, meta)] = memories.added
    assert secret_lines(text) == []
    # The metadata is stored next to the text and read back the same way
    assert all(secret_lines(str(value)) == [] for value in meta.values())
    assert all(secret not in text + str(meta) for secret in found.values())
