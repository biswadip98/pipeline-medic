"""Run the evals.

make eval        offline: replays recorded answers (CI runs this)
make eval-live   real model calls, by hand only; saves the answers again
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from agent.providers import ProviderError
from agent.rag.embed import LocalEmbedder

from evals import report, score, suite
from evals.cases import BASELINE, RESULTS, load_cases
from evals.snapshot import build_all

PROJECT = Path(__file__).resolve().parents[3]


def _commit() -> str:
    done = subprocess.run(
        ["git", "-C", str(PROJECT), "rev-parse", "--short=8", "HEAD"],
        capture_output=True,
        check=False,
    )
    dirty = subprocess.run(
        ["git", "-C", str(PROJECT), "status", "--porcelain", "--", ":!evals/results"],
        capture_output=True,
        check=False,
    )
    sha = done.stdout.decode().strip() or "unknown"
    return sha + ("+local changes" if dirty.stdout.strip() else "")


def _progress(name: str) -> None:
    print(f"  {name} ...", flush=True)


def evaluate(
    mode: str,
    results_folder: Path = RESULTS,
    only: set[str] | None = None,
    pause: float = 20.0,
) -> int:
    # Real calls cost quota and must be a person's decision, never a pipeline's
    if mode == "live" and os.environ.get("CI"):
        print("eval-live is manual only: it refuses to run in CI", file=sys.stderr)
        return 2
    cases = load_cases()
    embedder = LocalEmbedder()
    if mode == "live":
        run_id = uuid.uuid4().hex[:8]
        print(f"Live run {run_id}: asking the real model for the cases that need it")
        try:
            results = suite.live(
                cases, embedder, run_id, progress=_progress, only=only, pause=pause
            )
        except ProviderError as error:
            print(f"cannot run live: {error}", file=sys.stderr)
            return 2
    else:
        print("Offline run: replaying the recorded answers")
        results = suite.offline(cases, embedder, progress=_progress)
    current = score.scores(results)
    baseline = score.load_baseline(BASELINE)
    # A live run is allowed to score lower: it is how a person sees a regression
    # in the model or prompt. Only the offline run gates CI
    failures = score.regressions(current, baseline)
    day = datetime.now(UTC).date()
    name = report.stem(mode, day)
    previous = report.previous_run(results_folder, mode, name)
    card = report.build(
        mode, day, _commit(), results, current, baseline, failures, previous
    )
    text = report.markdown(card, previous)
    report.write(results_folder, name, card, text)
    print(text)
    print(f"Scorecard: evals/results/{name}.md and .json")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(text)
    errored = any(r.errored for r in results)
    return 1 if (failures and mode == "offline") or errored else 0


def update_baseline(allow_lower: bool) -> int:
    """Take the newest offline scorecard as the new baseline."""
    cards = sorted(p for p in RESULTS.glob("*.json") if not p.stem.endswith("-live"))
    if not cards:
        print("no offline scorecard yet: run `make eval` first", file=sys.stderr)
        return 2
    current = json.loads(cards[-1].read_text())["scores"]
    lower = score.regressions(current, score.load_baseline(BASELINE))
    if lower and not allow_lower:
        print("this would lower the baseline (use --allow-lower on purpose):")
        print("\n".join(f"- {line}" for line in lower))
        return 1
    score.save_baseline(BASELINE, current, f"from {cards[-1].stem}")
    print(f"baseline saved from {cards[-1].stem}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="evals")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "offline", help="replay recorded answers; fails below the baseline"
    )
    live = commands.add_parser(
        "live", help="real model calls (manual only); re-records answers"
    )
    live.add_argument("--only", nargs="+", help="case names; the rest are not run")
    live.add_argument("--pause", type=float, default=20.0, help="seconds between calls")
    base = commands.add_parser(
        "baseline", help="save the newest offline scores as the baseline"
    )
    base.add_argument("--allow-lower", action="store_true")
    snap = commands.add_parser(
        "snapshot", help="rebuild evals/cases from a shoplite clone"
    )
    snap.add_argument("--shoplite", type=Path, required=True)
    args = parser.parse_args()
    # The MCP library logs every refused call, even the expected ones
    logging.getLogger("mcp").setLevel(logging.CRITICAL)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "snapshot":
        build_all(args.shoplite)
        return
    if args.command == "baseline":
        sys.exit(update_baseline(args.allow_lower))
    if args.command == "live":
        only = set(args.only) if args.only else None
        sys.exit(evaluate("live", only=only, pause=args.pause))
    sys.exit(evaluate("offline"))
