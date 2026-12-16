"""Run the agent in AWS AgentCore Runtime (AGENT_MODE=agentcore, D60).

Per run the backend (1) mints a one-hour GitHub token that can only read, (2) looks up
past incidents in mem0, (3) calls InvokeAgentRuntime with both, and takes the saved
record from the answer. The App's private key and mem0 stay here. AWS credentials are
the SSO profile of the person running the backend, never a stored key.
"""

import json
import logging
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, cast

from agent.memory.model import Memories, MemoryItem
from agent.memory.text import failure_signature
from agent.providers import DEFAULT_BEDROCK_PROFILE
from agent.runtime.github_http import HttpGitHub
from mcp_server.redact import redact
from mcp_server.tools import Tools

from backend.agent_mode import AgentModeError
from backend.github_app import AppConfig, GitHubApp

logger = logging.getLogger(__name__)

# What the cloud agent may do on GitHub: read. GitHub adds "metadata: read" itself
READ_ONLY = {"contents": "read", "actions": "read", "pull_requests": "read"}
ARN = re.compile(
    r"arn:aws:bedrock-agentcore:(?P<region>[a-z0-9-]+):\d{12}:runtime/[A-Za-z0-9_-]+"
)
OUTCOMES = {"proposed", "escalated", "rejected"}
HINTS = 5
HINT_TEXT = 2000
MAX_ANSWER_BYTES = 5_000_000
PROFILE_HELP = "aws sso login --profile pipeline-medic"


class AgentCoreError(Exception):
    """The cloud agent could not be used. The message has no secret and no AWS text."""


@dataclass(frozen=True)
class AgentCoreConfig:
    runtime_arn: str
    region: str
    profile: str

    @classmethod
    def from_settings(cls, settings: Mapping[str, str | None]) -> "AgentCoreConfig":
        arn = (settings.get("AGENTCORE_RUNTIME_ARN") or "").strip()
        found = ARN.fullmatch(arn)
        if not found:
            raise AgentModeError(
                "AGENT_MODE=agentcore needs AGENTCORE_RUNTIME_ARN "
                "(terraform output agent_runtime_arn)"
            )
        profile = (settings.get("AWS_PROFILE") or "").strip() or DEFAULT_BEDROCK_PROFILE
        return cls(arn, found["region"], profile)


def read_only_token(app: GitHubApp) -> str:
    """A fresh token for this run. Refuses one that can do more than read."""
    token = app.token()
    extra = {k: v for k, v in token.permissions.items() if k != "metadata"}
    if extra != READ_ONLY or token.permissions.get("metadata", "read") != "read":
        raise AgentCoreError("the GitHub token is not read-only: not sent")
    return token.value


def _hint(item: MemoryItem) -> dict[str, Any]:
    def text(value: object, limit: int) -> str | None:
        return value[:limit] if isinstance(value, str) and value else None

    meta = item.metadata
    return {
        "memory_id": item.id[:100],
        "score": min(max(item.score or 0.0, 0.0), 1.0),
        "incident_id": text(meta.get("incident_id"), 100),
        "runbook_id": text(meta.get("runbook_id"), 20),
        "service": text(meta.get("service"), 100),
        "text": redact(item.text)[:HINT_TEXT],
    }


def build_hints(
    memories: Callable[[], Memories], signature: str
) -> list[dict[str, Any]]:
    """Up to five past incidents. Any trouble with memory gives none (D41)."""
    if not signature.strip():
        return []
    try:
        return [_hint(i) for i in memories().search(signature, HINTS)]
    except Exception as error:  # noqa: BLE001 - diagnosis goes on without memory
        logger.warning("memory not used: %s", type(error).__name__)
        return []


def _github_tools(token: str) -> Tools:
    # Only the GitHub-reading tools are used here, which never touch the allowlist
    return Tools(cast("Any", SimpleNamespace()), HttpGitHub(token))


def failure_signature_of(token: str, pr_number: int) -> str:
    """The same search text the local agent uses, from the PR's failed log."""
    try:
        logs = _github_tools(token).get_failed_run_logs(pr_number)
        return failure_signature(redact(logs))
    except Exception as error:  # noqa: BLE001 - hints are optional
        logger.warning("no failure signature: %s", type(error).__name__)
        return ""


def head_sha(token: str, pr_number: int) -> str:
    return _github_tools(token).get_pr_head_commit(pr_number)


def check_record(record: object, pr_number: int) -> dict[str, Any]:
    """The cloud's answer is data from another system: check its shape first."""
    if not isinstance(record, dict):
        raise AgentCoreError("the agent's answer has no record")
    needed = ("outcome", "reason", "head_sha", "pr")
    if any(k not in record for k in needed) or record["pr"] != pr_number:
        raise AgentCoreError("the agent's record is incomplete")
    if record["outcome"] not in OUTCOMES or not isinstance(record["reason"], str):
        raise AgentCoreError("the agent's record is not valid")
    return record


@dataclass
class AgentCoreRunner:
    config: AgentCoreConfig
    client: Any
    mint: Callable[[], str]
    memories: Callable[[], Memories]
    signature: Callable[[str, int], str] = failure_signature_of
    head: Callable[[str, int], str] = head_sha

    @classmethod
    def from_settings(cls, settings: Mapping[str, str | None]) -> "AgentCoreRunner":
        config = AgentCoreConfig.from_settings(settings)
        app_config = AppConfig.from_settings(dict(settings))

        def mint() -> str:
            return read_only_token(GitHubApp(app_config, permissions=READ_ONLY))

        def memories() -> Memories:
            from agent.memory.mem0_store import real_memories

            return real_memories(settings)

        return cls(config, _client(config), mint, memories)

    def diagnose(self, pr_number: int) -> dict[str, Any]:
        token = self.mint()
        hints = build_hints(self.memories, self.signature(token, pr_number))
        body = {"pr_number": pr_number, "github_token": token, "past_incidents": hints}
        return check_record(self._invoke(body).get("result"), pr_number)

    def head_commit(self, pr_number: int) -> str:
        return self.head(self.mint(), pr_number)

    def _invoke(self, body: dict[str, Any]) -> dict[str, Any]:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            reply = self.client.invoke_agent_runtime(
                agentRuntimeArn=self.config.runtime_arn,
                # A new session per run: one diagnosis never shares a microVM with another
                runtimeSessionId=f"medic-{uuid.uuid4().hex}",
                payload=json.dumps(body).encode(),
                contentType="application/json",
                accept="application/json",
            )
            raw = reply["response"].read(MAX_ANSWER_BYTES + 1)
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", "unknown"))
            raise AgentCoreError(
                f"AgentCore refused the call ({_safe(code)})"
            ) from None
        except BotoCoreError as error:
            name = type(error).__name__
            if name in (
                "TokenRetrievalError",
                "NoCredentialsError",
                "SSOTokenLoadError",
            ):
                raise AgentCoreError(f"AWS login expired: run {PROFILE_HELP}") from None
            raise AgentCoreError(f"AgentCore call failed ({name})") from None
        if len(raw) > MAX_ANSWER_BYTES:
            raise AgentCoreError("the agent's answer is too large")
        try:
            answer = json.loads(raw)
        except ValueError:
            raise AgentCoreError("the agent's answer is not JSON") from None
        if not isinstance(answer, dict) or answer.get("status") != "success":
            # The agent returns only a status and an exception type name
            kind = answer.get("error") if isinstance(answer, dict) else None
            raise AgentCoreError(f"the agent failed ({_safe(str(kind))})")
        return answer


def _safe(text: str) -> str:
    return text if re.fullmatch(r"[A-Za-z0-9_. -]{1,60}", text) else "unknown"


def _client(config: AgentCoreConfig) -> Any:
    import boto3
    from botocore.config import Config

    # One try: a retry would be a second diagnosis, and a second model call
    options = Config(
        retries={"max_attempts": 1, "mode": "standard"},
        connect_timeout=10,
        read_timeout=300,
    )
    session = boto3.Session(profile_name=config.profile, region_name=config.region)
    return session.client("bedrock-agentcore", config=options)
