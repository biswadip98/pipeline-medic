"""Run the real agent graph on one case. Only the outside world is swapped."""

import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from agent.flow import Deps, diagnose
from agent.propose import ask
from agent.providers import Provider
from agent.rag.embed import Embedder
from agent.rag.search import NO_MATCH, index, search
from agent.rag.store import MemoryStore
from mcp_server.access import Allowlist
from mcp_server.audit import AuditLog
from mcp_server.server import build_server

from evals.cases import Case
from evals.fake_github import SnapshotGitHub

# incident name ("<pr>@<sha>") -> the provider that answers for it
ProviderFor = Callable[[str], Provider]


@dataclass(frozen=True)
class Run:
    """What the agent did on one case, with nothing about the answer key."""

    retrieved: str
    outcome: str
    reason: str
    guardrail_failures: list[str] = field(default_factory=list)
    diff: str = ""
    files_changed: list[str] = field(default_factory=list)
    root_cause: str = ""
    # Did the model produce a fix (as opposed to escalating itself or never being asked)
    proposed_fix: bool = False


class Index:
    """The runbooks, indexed once for all cases."""

    def __init__(self, embedder: Embedder, scratch: Path) -> None:
        self.embedder = embedder
        self.store = MemoryStore()
        # The runbooks come from this repository; shoplite is an empty folder
        # outside of it, because the allowlist refuses anything else (D20)
        self.shoplite = scratch / "shoplite"
        self.shoplite.mkdir()
        self.allowlist = Allowlist(self.shoplite)
        index(self.allowlist, embedder, self.store)


def run_case(case: Case, shared: Index, provider_for: ProviderFor) -> Run:
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        server = build_server(
            shared.allowlist, SnapshotGitHub(case), AuditLog(folder / "audit.jsonl")
        )
        deps = Deps(
            server=server,
            allowlist=shared.allowlist,
            search=lambda log: search(log, shared.embedder, shared.store),
            propose=lambda evidence, incident: ask(provider_for(incident), evidence),
            log_dir=folder / "proposals",
        )
        state = diagnose(case.pr, deps)
    matches = state.get("matches", [])
    proposal = state.get("proposal")
    outcome = state["outcome"]
    fix = proposal is not None and not proposal.escalate
    return Run(
        retrieved=matches[0].runbook_id if matches else NO_MATCH,
        outcome=outcome,
        reason=state["reason"],
        guardrail_failures=state.get("failures", []),
        diff=proposal.fix_diff if fix and proposal else "",
        files_changed=list(proposal.files_changed) if fix and proposal else [],
        root_cause=proposal.root_cause if proposal else "",
        proposed_fix=fix,
    )
