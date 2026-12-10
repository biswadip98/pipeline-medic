"""Gather what is known about a failed PR, through the MCP tools and nothing else."""

import asyncio
import json
from dataclasses import dataclass, field

from mcp import Client
from mcp_server.server import GuardedServer

from agent import tracing

MAX_FILES = 8
MAX_FILE_CHARS = 20_000
# Generated and long: they would crowd out everything else
LOCKFILES = {"uv.lock", "package-lock.json"}
MANIFESTS = ("pyproject.toml", "package.json")


class EvidenceError(Exception):
    """A tool refused or failed. Its message is already redacted."""


def call_tool(server: GuardedServer, name: str, **arguments: object) -> str:
    """Call through a real MCP client, so every call is audited and redacted."""

    async def run() -> tuple[bool, str]:
        async with Client(server) as client:
            result = await client.call_tool(name, arguments)
        return result.is_error, "".join(block.text for block in result.content)

    # The arguments (a PR number, a path) are traced; the result only by its size
    with tracing.span(
        f"mcp.{name}",
        "TOOL",
        **{"tool.name": name, "input.value": json.dumps(arguments)},
    ) as span:
        failed, text = asyncio.run(run())
        tracing.set_attrs(span, **{"output.length": len(text), "tool.error": failed})
    if failed:
        raise EvidenceError(f"{name}: {text}")
    return text


def head_commit(server: GuardedServer, pr_number: int) -> str:
    return call_tool(server, "get_pr_head_commit", pr_number=pr_number).strip()


@dataclass(frozen=True)
class Evidence:
    logs: str
    changed_files: str
    files: dict[str, str] = field(default_factory=dict)
    not_shown: list[str] = field(default_factory=list)


def _wanted(changed_files: str) -> tuple[list[str], list[str]]:
    """The changed files, and the manifests of the services they belong to."""
    changed, manifests = [], []
    for line in changed_files.splitlines():
        status, found, path = line.partition(": ")
        if not found or status == "removed":
            continue
        changed.append(path)
        parts = path.split("/")
        if parts[0] == "services" and len(parts) > 2:
            manifests += [f"services/{parts[1]}/{name}" for name in MANIFESTS]
    return changed, [m for m in dict.fromkeys(manifests) if m not in changed]


def collect(server: GuardedServer, pr_number: int) -> Evidence:
    logs = call_tool(server, "get_failed_run_logs", pr_number=pr_number)
    changed_files = call_tool(server, "get_pr_changed_files", pr_number=pr_number)
    changed, manifests = _wanted(changed_files)
    files: dict[str, str] = {}
    not_shown = []
    for path in changed + manifests:
        if len(files) >= MAX_FILES or path.rsplit("/", 1)[-1] in LOCKFILES:
            not_shown.append(path)
            continue
        try:
            text = call_tool(server, "read_file", path=path, pr_number=pr_number)
        except EvidenceError:
            # A service has only one kind of manifest, so a miss is expected
            if path in changed:
                not_shown.append(path)
            continue
        # Never cut a file: a diff written against half a file would not apply
        if len(text) > MAX_FILE_CHARS:
            not_shown.append(path)
        else:
            files[path] = text
    return Evidence(logs, changed_files, files, not_shown)
