"""The AgentCore Runtime contract (checked 2026-12-15): listen on 0.0.0.0:8080,
POST /invocations runs one diagnosis, GET /ping says Healthy or HealthyBusy.

The agent here only reads. The backend sends the PR number, a read-only GitHub token
and the past-incident hints; the answer is the saved record. Nothing is applied.
"""

import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from mcp_server.access import Allowlist
from mcp_server.server import build_server

from agent.budget import CallLedger
from agent.flow import Deps, diagnose
from agent.memory.model import MemoryItem
from agent.memory.recall import recall
from agent.propose import propose
from agent.rag.embed import Embedder
from agent.rag.search import search
from agent.rag.store import MemoryStore
from agent.runtime import egress, index, logs
from agent.runtime.github_http import HttpGitHub
from agent.runtime.ledger import DEFAULT_KEY, S3CallLedger
from agent.runtime.schemas import Invocation, PastHint
from agent.runtime.scrub import Scrubber
from agent.runtime.secrets import DEFAULT_SECRET, load_secret

logger = logging.getLogger("agent.runtime")


@dataclass(frozen=True)
class Config:
    ledger_bucket: str
    secret_id: str = DEFAULT_SECRET
    ledger_key: str = DEFAULT_KEY
    region: str = "us-east-1"
    provider: str = "groq"
    model: str = ""
    # Only for local stand-ins of S3 and Secrets Manager. The cloud sets none
    extra_hosts: tuple[str, ...] = field(default_factory=tuple)
    endpoint_url: str | None = None

    def allowed_hosts(self) -> set[str]:
        """Everything beyond the fixed list: named AWS hosts, the platform's credential
        address, and the deployer's stand-ins (none in the cloud)."""
        return (
            egress.aws_hosts(
                self.region, self.ledger_bucket, bedrock=self.provider == "bedrock"
            )
            | egress.credential_hosts(os.environ)
            | set(self.extra_hosts)
        )

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ
        bucket = env.get("LEDGER_BUCKET", "").strip()
        if not bucket:
            raise SystemExit("LEDGER_BUCKET is not set")
        hosts = tuple(h for h in env.get("EGRESS_EXTRA_HOSTS", "").split(",") if h)
        return cls(
            ledger_bucket=bucket,
            secret_id=env.get("GROQ_SECRET_ID") or DEFAULT_SECRET,
            ledger_key=env.get("LEDGER_KEY") or DEFAULT_KEY,
            region=env.get("AWS_REGION") or "us-east-1",
            provider=env.get("LLM_PROVIDER") or "groq",
            model=env.get("GROQ_MODEL", ""),
            extra_hosts=hosts,
            endpoint_url=env.get("AWS_ENDPOINT_URL") or None,
        )


class HintMemories:
    """The hints from the request, shaped like mem0's answers so `recall` can use them."""

    def __init__(self, hints: list[PastHint]) -> None:
        self._hints = hints

    def search(self, query: str, top_k: int) -> list[MemoryItem]:
        return [
            MemoryItem(
                h.memory_id,
                h.text,
                h.score,
                {
                    "incident_id": h.incident_id,
                    "runbook_id": h.runbook_id,
                    "service": h.service,
                },
            )
            for h in sorted(self._hints, key=lambda h: -h.score)[:top_k]
        ]


def _aws_client(name: str, config: Config) -> Any:
    import boto3
    from botocore.config import Config as BotoConfig

    # A short retry is safe here: the ledger's writes are conditional, and the key is read once
    options = BotoConfig(
        retries={"max_attempts": 2, "mode": "standard"},
        connect_timeout=5,
        read_timeout=20,
    )
    return boto3.client(
        name,
        region_name=config.region,
        endpoint_url=config.endpoint_url,
        config=options,
    )


class Runtime:
    """What is built once at start-up: the key, the index, the embedder, the ledger."""

    def __init__(
        self,
        config: Config,
        *,
        s3: Any = None,
        secrets: Any = None,
        embedder: Embedder | None = None,
        store: MemoryStore | None = None,
        github: Any = HttpGitHub,
    ) -> None:
        self.config = config
        self.groq_key = load_secret(
            secrets or _aws_client("secretsmanager", config), config.secret_id
        )
        self.scrub = Scrubber(self.groq_key)
        if embedder is None:
            from agent.rag.embed import LocalEmbedder

            embedder = LocalEmbedder()
        self.embedder = embedder
        self.store = store or index.load(index.index_path())
        self.s3 = s3 or _aws_client("s3", config)
        self.github = github
        self.allowlist = Allowlist.from_env()
        self.work_dir = Path(tempfile.mkdtemp(prefix="medic-"))
        self.settings = {
            "LLM_PROVIDER": config.provider,
            "GROQ_API_KEY": self.groq_key,
            "GROQ_MODEL": config.model,
            "AWS_REGION": config.region,
            "AGENT_RUNTIME": "cloud",
        }

    def facts(self) -> dict[str, str]:
        """What to look at in the first log line of a new deployment. No secrets."""
        signer = getattr(self.s3, "_request_signer", None)
        method = getattr(getattr(signer, "_credentials", None), "method", None)
        return {
            "credentials": str(method or "unknown"),
            "region": self.config.region,
            "provider": self.config.provider,
            "model": self.config.model,
            "egress_hosts": ",".join(sorted(self.config.allowed_hosts())),
        }

    def ledger(self) -> CallLedger:
        return S3CallLedger(self.s3, self.config.ledger_bucket, self.config.ledger_key)

    def deps(self, request: Invocation) -> Deps:
        hints = HintMemories(request.past_incidents)
        reader = self.github(request.github_token.get_secret_value())
        ledger = self.ledger()
        return Deps(
            server=build_server(self.allowlist, reader, logs.LogAudit()),
            allowlist=self.allowlist,
            search=lambda log: search(log, self.embedder, self.store),
            propose=lambda evidence, incident: propose(
                evidence, self.settings, incident=incident, ledger=ledger
            ),
            recall=lambda signature: recall(lambda: hints, signature),  # type: ignore[arg-type]
            log_dir=self.work_dir / "proposals",
        )


def create_app(runtime: Runtime | None = None) -> FastAPI:
    box: dict[str, Runtime] = {}
    busy = threading.Lock()
    waiting = {"count": 0}

    def get() -> Runtime:
        if "runtime" not in box:
            config = Config.from_env()
            restore = egress.install(
                config.allowed_hosts()
            )  # first, before any connection
            try:
                box["runtime"] = Runtime(config)
                logs.setup(box["runtime"].scrub)
                logger.info("runtime started", extra=box["runtime"].facts())
            except BaseException:
                restore()
                raise
        return box["runtime"]

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        get()  # fail now, not on the first request, if the key or index is missing
        yield

    app = FastAPI(
        title="PipelineMedic agent runtime",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    if runtime is not None:
        box["runtime"] = runtime

    @app.exception_handler(RequestValidationError)
    def invalid(request: Request, error: RequestValidationError) -> Response:
        # FastAPI's own answer repeats the input, which holds the GitHub token
        fields = [".".join(str(p) for p in e["loc"][1:]) for e in error.errors()]
        body = {"status": "error", "error": "invalid request", "fields": fields}
        return Response(
            json.dumps(body), status_code=422, media_type="application/json"
        )

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"status": "HealthyBusy" if waiting["count"] else "Healthy"}

    @app.post("/invocations")
    def invoke(request: Invocation) -> Response:
        rt = get()
        waiting["count"] += 1
        started = time.monotonic()
        try:
            # One diagnosis at a time: the usage counters are per process
            with busy:
                state = diagnose(request.pr_number, rt.deps(request))
        except Exception as error:  # noqa: BLE001 - the caller gets a code, not text
            logger.error("diagnosis failed", extra={"error": type(error).__name__})
            return _json(
                500, {"status": "error", "error": type(error).__name__}, rt, request
            )
        finally:
            waiting["count"] -= 1
        record = state["record"]
        logger.info(
            "diagnosis done",
            extra={
                "pr": request.pr_number,
                "outcome": record["outcome"],
                "runbook_id": record["runbook_id"],
                "seconds": round(time.monotonic() - started, 1),
            },
        )
        return _json(200, {"status": "success", "result": record}, rt, request)

    return app


def _json(
    code: int, body: dict[str, Any], rt: Runtime, request: Invocation
) -> Response:
    # The keys are removed from the text, so the answer cannot carry them out
    text = Scrubber(rt.groq_key, request.github_token.get_secret_value())(
        json.dumps(body, default=str)
    )
    return Response(text, status_code=code, media_type="application/json")
