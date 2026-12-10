"""uv run medic diagnose --pr <number>"""

import argparse
import logging
import re
from typing import Literal

from mcp_server.access import Allowlist
from mcp_server.audit import AuditLog
from mcp_server.github import GhCli
from mcp_server.redact import redact
from mcp_server.server import build_server

from agent import tracing
from agent.budget import CallLedger
from agent.flow import Deps, State, diagnose
from agent.memory.mem0_store import real_memories
from agent.memory.recall import recall
from agent.propose import load_settings, propose
from agent.rag.embed import LocalEmbedder
from agent.rag.search import Match, search
from agent.rag.store import DEFAULT_URL, PgStore

# Model and log text could carry codes that rewrite what the terminal shows
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def build_deps() -> Deps:
    settings = load_settings()
    tracing.setup(settings)
    allowlist = Allowlist.from_env()

    def find(log: str) -> list[Match] | Literal["NO_MATCH"]:
        store = PgStore(settings.get("DATABASE_URL") or DEFAULT_URL)
        return search(log, LocalEmbedder(), store)

    return Deps(
        server=build_server(allowlist, GhCli(), AuditLog.from_env()),
        allowlist=allowlist,
        search=find,
        propose=lambda evidence, incident: propose(
            evidence, settings, incident=incident, ledger=CallLedger()
        ),
        recall=lambda signature: recall(lambda: real_memories(settings), signature),
    )


def summary(state: State) -> str:
    matches = state.get("matches", [])
    proposal = state.get("proposal")
    lines = [
        f"PR #{state['pr']}: {state['outcome'].upper()}",
        f"Commit: {state.get('head_sha') or 'unknown'}",
        f"Trace: {state.get('trace_id') or 'none'}",
        f"Runbook: {matches[0].runbook_id if matches else 'none'}",
        f"Reason: {state['reason']}",
    ]
    if state["outcome"] == "proposed" and proposal:
        lines += [
            f"Root cause: {proposal.root_cause}",
            f"Files: {', '.join(proposal.files_changed)}",
            f"Confidence: {proposal.confidence:.0%}",
        ]
    lines += [f"Saved: {state['saved']}", "Nothing was changed or re-run."]
    return _CONTROL.sub("", redact("\n".join(lines)))


def positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(prog="medic")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("diagnose", help="look at a failed pull request")
    command.add_argument("--pr", type=positive, required=True, help="PR number")
    args = parser.parse_args()
    deps = build_deps()
    # The MCP library logs every refused call, even the expected ones such as
    # looking for a manifest a service does not have. Real failures show up in
    # the summary, and every call is in the audit log.
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    # httpx logs the address of every request at INFO level
    logging.getLogger("httpx").setLevel(logging.WARNING)
    print(summary(diagnose(args.pr, deps)))
