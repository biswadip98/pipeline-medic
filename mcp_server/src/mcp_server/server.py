"""The MCP server. Every call passes through call_tool: audit, then redact."""

from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from mcp_server.access import AccessDenied, Allowlist
from mcp_server.audit import AuditLog
from mcp_server.errors import ToolFailure
from mcp_server.github import GhCli, GitHubReader
from mcp_server.redact import redact
from mcp_server.tools import Tools

PrNumber = Annotated[int, Field(strict=True, gt=0)]


class GuardedServer(MCPServer):
    """One door for all calls, so no tool can skip the audit or the redaction."""

    def __init__(self, audit: AuditLog) -> None:
        super().__init__("shoplite-readonly")
        self.audit = audit

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        context: Context | None = None,
    ) -> CallToolResult:
        # First, so failed calls are recorded too. No record, no call.
        try:
            self.audit.record(name, arguments)
        except OSError:
            raise ToolError("audit log cannot be written") from None
        try:
            result = await super().call_tool(name, arguments, context)
        except ToolError as error:
            cause = error.__cause__
            safe = isinstance(cause, AccessDenied | ToolFailure)
            # "from None" keeps the unredacted original out of the SDK's own log
            raise ToolError(redact(str(cause if safe else error))) from None
        if not all(isinstance(block, TextContent) for block in result.content):
            raise ToolError("only text results are allowed")
        content = [
            TextContent(type="text", text=redact(b.text)) for b in result.content
        ]
        return result.model_copy(
            update={"content": content, "structured_content": None}
        )


def build_server(
    allowlist: Allowlist, github: GitHubReader, audit: AuditLog
) -> GuardedServer:
    server = GuardedServer(audit)
    tools = Tools(allowlist, github)
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False)

    def add(function: Any, description: str) -> None:
        server.add_tool(
            function,
            description=description,
            annotations=read_only,
            structured_output=False,
        )

    def get_failed_run_logs(pr_number: PrNumber) -> str:
        return tools.get_failed_run_logs(pr_number)

    def get_pr_changed_files(pr_number: PrNumber) -> str:
        return tools.get_pr_changed_files(pr_number)

    def get_pr_head_commit(pr_number: PrNumber) -> str:
        return tools.get_pr_head_commit(pr_number)

    def read_file(path: str, pr_number: PrNumber | None = None) -> str:
        return tools.read_file(path, pr_number)

    add(get_failed_run_logs, "Logs of the failed CI step for a shoplite pull request.")
    add(get_pr_changed_files, "Files changed by a shoplite pull request.")
    add(get_pr_head_commit, "The newest commit (SHA) of a shoplite pull request.")
    add(
        read_file,
        "Read a committed shoplite file. Path relative to the repo root. With"
        " pr_number, the version in that pull request.",
    )
    return server


def main() -> None:
    build_server(Allowlist.from_env(), GhCli(), AuditLog.from_env()).run("stdio")
