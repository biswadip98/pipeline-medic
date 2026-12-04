"""Command line: uv run chaos <list|inject|status|reset>."""

import argparse
import sys

from chaos.lab import Lab, LabError, ci_result, clone_dir
from chaos.scenarios import ScenarioError, find, load_all


def cmd_list(lab: Lab, args: argparse.Namespace) -> None:
    for s in load_all():
        print(f"{s.id:<21} {s.service:<11} {s.runbook:<7} {s.title}")
        print(f"{'':<21} fails at: {s.expected_failing_step}")


def cmd_inject(lab: Lab, args: argparse.Namespace) -> None:
    print(lab.inject(find(args.id)))


def cmd_status(lab: Lab, args: argparse.Namespace) -> None:
    prs = lab.open_prs()
    if not prs:
        print("No open chaos PRs.")
    for pr in prs:
        result = ci_result(pr["statusCheckRollup"])
        print(f"#{pr['number']}  {result:<14} {pr['headRefName']}  {pr['url']}")


def cmd_reset(lab: Lab, args: argparse.Namespace) -> None:
    closed, deleted = lab.reset()
    print(f"Closed {len(closed)} PR(s), deleted {len(deleted)} branch(es).")
    for branch in deleted:
        print(f"  {branch}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chaos", description="Break shoplite on purpose."
    )
    commands = parser.add_subparsers(required=True)
    for name, handler, help_text in (
        ("list", cmd_list, "show all scenarios"),
        ("inject", cmd_inject, "open a PR with one failure"),
        ("status", cmd_status, "show open chaos PRs and CI results"),
        ("reset", cmd_reset, "close chaos PRs and delete chaos/* branches"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.set_defaults(handler=handler)
        if name == "inject":
            command.add_argument("id", help="scenario id, see `chaos list`")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.handler(Lab(clone_dir()), args)
    except (LabError, ScenarioError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
