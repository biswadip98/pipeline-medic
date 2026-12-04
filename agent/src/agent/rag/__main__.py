"""uv run python -m agent.rag <index | search FILE>"""

import argparse
import sys
from pathlib import Path

from mcp_server.access import Allowlist

from agent.propose import load_settings
from agent.rag.embed import LocalEmbedder
from agent.rag.search import NO_MATCH, index, search
from agent.rag.store import DEFAULT_URL, PgStore


def main() -> None:
    parser = argparse.ArgumentParser(prog="agent.rag")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("index", help="read runbooks/ into the database")
    find = commands.add_parser("search", help="find runbooks for a log")
    find.add_argument("file", help="a log file, or - to read standard input")
    args = parser.parse_args()

    store = PgStore(load_settings().get("DATABASE_URL") or DEFAULT_URL)
    embedder = LocalEmbedder()
    if args.command == "index":
        print(f"Indexed {index(Allowlist.from_env(), embedder, store)} chunks.")
        return
    # A log typed in by a person, not something the agent chose to read
    log = sys.stdin.read() if args.file == "-" else Path(args.file).read_text()
    result = search(log, embedder, store)
    if result == NO_MATCH:
        print(NO_MATCH)
        return
    for m in result:
        print(f"{m.runbook_id}  score {m.score:.3f}  {m.section}")


main()
