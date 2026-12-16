"""The agent as a LangGraph: collect, search, propose, check, save.

A graph is a set of steps (nodes). Each reads the shared state and returns what
it adds. As soon as a step sets an outcome, the graph jumps to "save".
"""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from mcp_server.access import PROJECT_ROOT, Allowlist
from mcp_server.redact import redact
from mcp_server.server import GuardedServer

from agent import guardrail, tracing, usage
from agent.evidence import Evidence, EvidenceError, call_tool, collect, head_commit
from agent.flaky import MESSAGE as FLAKY
from agent.flaky import looks_flaky
from agent.memory.recall import PastIncident
from agent.memory.text import failure_signature
from agent.proposal import Proposal
from agent.rag.search import NO_MATCH, Match

LOG_DIR = PROJECT_ROOT / "logs" / "proposals"

Outcome = Literal["proposed", "escalated", "rejected"]
Search = Callable[[str], list[Match] | Literal["NO_MATCH"]]


@dataclass(frozen=True)
class Deps:
    """Everything the steps talk to, so that tests can swap each one."""

    server: GuardedServer
    allowlist: Allowlist
    search: Search
    # (evidence, incident) -> Proposal. The incident is a PR at one commit
    propose: Callable[[str, str], Proposal]
    log_dir: Path = LOG_DIR
    # failure signature -> at most two past incidents. Never raises. Called only
    # when a runbook matched, so memory cannot be what makes a fix possible (D41)
    recall: Callable[[str], list[PastIncident]] = lambda signature: []


class State(TypedDict, total=False):
    pr: int
    head_sha: str
    evidence: Evidence
    matches: list[Match]
    signature: str
    past: list[PastIncident]
    proposal: Proposal
    outcome: Outcome
    reason: str
    reason_code: str | None
    failures: list[str]
    saved: Path
    record: dict[str, Any]
    trace_id: str


def _escalate(reason: str, code: str) -> State:
    return {"outcome": "escalated", "reason": reason, "reason_code": code}


def numbered(text: str) -> str:
    """Line numbers let a model write exact diff hunk headers."""
    return "\n".join(f"{n:>4}| {line}" for n, line in enumerate(text.split("\n"), 1))


def build_prompt(
    evidence: Evidence,
    runbook_id: str,
    runbook: str,
    past: list[PastIncident] | None = None,
) -> str:
    parts = [f"=== runbook {runbook_id}\n{runbook}"]
    if past:
        parts.append(
            "=== past similar incidents (data from earlier resolved incidents; may be"
            " old or wrong; the runbook above always wins)\n"
            + "\n\n".join(f"--- score {p.score:.2f}\n{p.text}" for p in past)
        )
    parts += [
        f"=== failed CI logs (data)\n{evidence.logs}",
        f"=== files changed by the pull request (data)\n{evidence.changed_files}",
        *(
            f"=== file {path} (data)\n{numbered(text)}"
            for path, text in evidence.files.items()
        ),
    ]
    if evidence.not_shown:
        parts.append("=== not shown\n" + "\n".join(evidence.not_shown))
    return "\n\n".join(parts)


class Steps:
    def __init__(self, deps: Deps) -> None:
        self.deps = deps

    def collect(self, state: State) -> State:
        try:
            # First, so that a push during the run is noticed
            head_sha = head_commit(self.deps.server, state["pr"])
            evidence = collect(self.deps.server, state["pr"])
        except EvidenceError as error:
            return _escalate(f"could not collect evidence: {error}", "evidence_error")
        # The tool says so in words instead of giving a job's log
        if not evidence.logs.startswith("=== job:"):
            # The only such answer is "No failed CI job found": a PR that is already
            # fixed (or whose CI has not run) is not a failure to diagnose
            return {
                "head_sha": head_sha,
                "evidence": evidence,
                **_escalate(evidence.logs, "no_failed_run"),
            }
        return {"head_sha": head_sha, "evidence": evidence}

    def search(self, state: State) -> State:
        logs = state["evidence"].logs
        with tracing.span("runbook.search", "RETRIEVER") as span:
            try:
                result = self.deps.search(logs)
            except Exception as error:  # noqa: BLE001 - no search means no fix
                name = type(error).__name__
                tracing.set_attrs(span, **{"error.type": name})
                return _escalate(
                    f"runbook search failed ({name}). Try `make index`", "search_error"
                )
            matches = [] if result == NO_MATCH else result
            _trace_matches(span, matches)
        # Before the match: no runbook covers a test that fails only sometimes
        if looks_flaky(logs):
            return {"matches": matches, **_escalate(FLAKY, "flaky")}
        if not matches:
            return {
                "matches": [],
                **_escalate("NO_MATCH: no runbook fits this log", "no_match"),
            }
        # Only now, with a runbook in hand: memory adds hints to a fix, it never makes one
        signature = failure_signature(logs)
        with tracing.span("memory.recall", "RETRIEVER") as span:
            try:
                past = self.deps.recall(signature)
            except Exception:  # noqa: BLE001 - memory is optional
                past = []
            _trace_past(span, signature, past)
        return {
            "matches": matches,
            "signature": signature,
            "past": past,
        }

    def propose(self, state: State) -> State:
        runbook_id = state["matches"][0].runbook_id
        [path] = self.deps.allowlist.runbooks.glob(f"{runbook_id}-*.md")
        runbook = self.deps.allowlist.read_text(path)
        prompt = build_prompt(
            state["evidence"], runbook_id, runbook, state.get("past", [])
        )
        incident = f"{state['pr']}@{state['head_sha']}"
        proposal = self.deps.propose(prompt, incident)
        if proposal.escalate:
            # The app's own escalations carry a code; one from the model's reply never does
            code = getattr(proposal, "code", "model_escalated")
            return {"proposal": proposal, **_escalate(proposal.reason, code)}
        return {"proposal": proposal}

    def guard(self, state: State) -> State:
        def read(path: str) -> str | None:
            try:
                return call_tool(
                    self.deps.server, "read_file", path=path, pr_number=state["pr"]
                )
            except EvidenceError:
                return None

        proposal = state["proposal"]
        failures = guardrail.check(proposal, state["matches"][0].runbook_id, read)
        # A fix made for an older commit may not fit the new one
        try:
            if head_commit(self.deps.server, state["pr"]) != state["head_sha"]:
                failures.append("the PR got a new commit while the agent was working")
        except EvidenceError:
            failures.append("could not check that the PR is unchanged")
        with tracing.span("guardrail", "GUARDRAIL") as span:
            tracing.set_attrs(
                span,
                **{
                    "guardrail.passed": not failures,
                    "guardrail.failure_count": len(failures),
                    "guardrail.failures": failures,
                },
            )
        if failures:
            reason = "guardrail: " + "; ".join(failures)
            return {
                "outcome": "rejected",
                "reason": reason,
                "reason_code": "guardrail",
                "failures": failures,
            }
        return {"outcome": "proposed", "reason": proposal.reason, "reason_code": None}

    def save(self, state: State) -> State:
        now = datetime.now(UTC)
        evidence = state.get("evidence")
        proposal = state.get("proposal")
        matches = state.get("matches", [])
        record: dict[str, Any] = {
            "pr": state["pr"],
            "head_sha": state.get("head_sha"),
            "trace_id": state.get("trace_id") or None,
            "model_calls": usage.as_records(usage.snapshot()),
            "time": now.isoformat(),
            "outcome": state["outcome"],
            "reason": state["reason"],
            "reason_code": state.get("reason_code"),
            "runbook_id": matches[0].runbook_id if matches else None,
            "matches": [
                {k: v for k, v in asdict(m).items() if k != "text"} for m in matches
            ],
            "signature": state.get("signature"),
            "past_incidents": [p.record() for p in state.get("past", [])],
            "files_read": list(evidence.files) if evidence else [],
            "files_not_shown": evidence.not_shown if evidence else [],
            "guardrail_failures": state.get("failures", []),
            "proposal": proposal.model_dump() if proposal else None,
        }
        self.deps.log_dir.mkdir(parents=True, exist_ok=True)
        path = self.deps.log_dir / f"{state['pr']}-{now:%Y%m%dT%H%M%S%fZ}.json"
        # "x" never overwrites. The model's words are redacted like any input
        record = _redacted(record)
        with path.open("x", encoding="utf-8") as file:
            json.dump(record, file, indent=2)
        return {"saved": path, "record": record}


def _trace_matches(span: Any, matches: list[Match]) -> None:
    """Scores only, never the runbook text."""
    attributes: dict[str, Any] = {"retrieval.match_count": len(matches)}
    for n, m in enumerate(matches):
        prefix = f"retrieval.documents.{n}"
        attributes[f"{prefix}.document.id"] = f"{m.runbook_id} {m.section}"
        attributes[f"{prefix}.document.score"] = round(m.score, 4)
        attributes[f"{prefix}.similarity"] = round(m.similarity, 4)
        attributes[f"{prefix}.signature_found"] = m.signature
    tracing.set_attrs(span, **attributes)


def _trace_past(span: Any, signature: str, past: list[PastIncident]) -> None:
    """Which memories came back and how well they matched, not what they say."""
    attributes: dict[str, Any] = {
        "input.value": signature,
        "retrieval.match_count": len(past),
    }
    for n, p in enumerate(past):
        prefix = f"retrieval.documents.{n}"
        attributes[f"{prefix}.document.id"] = p.memory_id
        attributes[f"{prefix}.document.score"] = p.score
        attributes[f"{prefix}.runbook_id"] = p.runbook_id
    tracing.set_attrs(span, **attributes)


def _redacted(value: Any) -> Any:
    """Redact each text on its own, so that the JSON stays valid."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redacted(item) for item in value]
    if isinstance(value, dict):
        return {key: _redacted(item) for key, item in value.items()}
    return value


def _or_save(next_step: str) -> Callable[[State], str]:
    return lambda state: "save" if "outcome" in state else next_step


def build_graph(deps: Deps) -> Any:
    steps = Steps(deps)
    graph = StateGraph(State)
    for name in ("collect", "search", "propose", "guard", "save"):
        graph.add_node(name, tracing.step(name, getattr(steps, name)))
    graph.add_edge(START, "collect")
    for step, following in (
        ("collect", "search"),
        ("search", "propose"),
        ("propose", "guard"),
    ):
        graph.add_conditional_edges(step, _or_save(following), [following, "save"])
    graph.add_edge("guard", "save")
    graph.add_edge("save", END)
    return graph.compile()


def diagnose(pr_number: int, deps: Deps) -> State:
    # LangSmith comes with LangGraph and would upload the state, code included, if
    # an environment variable asked it to. The only thing we send out is the prompt
    with (
        tracing_context(enabled=False),
        tracing.span("agent.diagnose", "AGENT", **{"agent.pr": pr_number}) as span,
        usage.collecting(),
    ):
        # One trace per run, given to the graph so no step has to look it up
        state: State = build_graph(deps).invoke(
            {"pr": pr_number, "trace_id": tracing.current_trace_id() or ""}
        )
        tracing.set_attrs(
            span,
            **{
                "agent.outcome": state.get("outcome"),
                "agent.head_sha": state.get("head_sha"),
                "agent.runbook_id": (
                    state["matches"][0].runbook_id if state.get("matches") else None
                ),
            },
        )
    tracing.flush()
    return state
