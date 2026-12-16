"""The API. Every endpoint needs a token. It starts the agent, keeps what it found,
records who decided and writes down every action. After an approval it hands the
incident to the executor (D32); the agent itself can never execute anything."""

import ipaddress
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

import psycopg
from agent.memory.mem0_store import real_memories
from agent.memory.model import Memories, MemoryItem
from agent.propose import load_settings
from agent.rag.store import DEFAULT_URL
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
)
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest

from backend import approvals, events, metrics, rerun, store
from backend.approvals import HeadCommit, Refusal, User
from backend.db import connect, init_db
from backend.executor import Executor, real_hub
from backend.github_login import GitHubUnavailable, Verifier, real_verifier
from backend.runner import Diagnose, runners
from backend.schemas import (
    Approve,
    AuditEntryOut,
    DecisionOut,
    DuplicateCheck,
    GitHubSignIn,
    IncidentDetail,
    IncidentSummary,
    MemoryOut,
    MeOut,
    NewIncident,
    Reject,
    SessionOut,
)
from backend.worker import DEFAULT_INTERVAL, ResumeWorker

logger = logging.getLogger(__name__)

# Roles grow in power from left to right. Deciding is the one exception (below)
READ = {"viewer", "investigator", "approver", "admin"}
INVESTIGATE = READ - {"viewer"}
# Exactly "approver": an admin manages users and should not also sign off fixes
DECIDE = {"approver"}
# Memories can be read and deleted by admins only: they feed later prompts
ADMIN = {"admin"}
MEMORY_LIST_LIMIT = 100
DEFAULT_TTL_MINUTES = 30


# A request that went through a proxy says so with one of these. A scraper does not
PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-real-ip", "x-forwarded-host")


def _client(request: Request) -> str:
    return request.client.host[:64] if request.client else "none"


def _is_local(request: Request) -> bool:
    if any(name in request.headers for name in PROXY_HEADERS) or not request.client:
        return False
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    # ::ffff:127.0.0.1 is the same machine written the IPv6 way
    mapped = getattr(address, "ipv4_mapped", None)  # only IPv6 has it
    return (mapped or address).is_loopback


def approval_ttl(setting: str | None) -> timedelta:
    minutes = int(setting) if setting else DEFAULT_TTL_MINUTES
    if minutes < 1:
        raise ValueError("APPROVAL_TTL_MINUTES must be 1 or more")
    return timedelta(minutes=minutes)


def create_app(
    database_url: str | None = None,
    diagnose: Diagnose | None = None,
    live_head: HeadCommit | None = None,
    approval_ttl_minutes: int | None = None,
    execute: Callable[[UUID], None] | None = None,
    events_poll_seconds: float = 1.0,
    events_lifetime_seconds: float = 300.0,
    verify_github: Verifier | None = None,
    resumer: Executor | None = None,
    memories: Callable[[], Memories] | None = None,
    resume_interval_seconds: float = DEFAULT_INTERVAL,
) -> FastAPI:
    settings = load_settings()
    # Where the agent runs (AGENT_MODE). A bad or incomplete setting stops the start
    run_here, head_here = runners(settings)
    diagnose = diagnose or run_here
    live_head = live_head or head_here
    url = database_url or settings.get("DATABASE_URL") or DEFAULT_URL
    ttl = approval_ttl(
        str(approval_ttl_minutes)
        if approval_ttl_minutes is not None
        else settings.get("APPROVAL_TTL_MINUTES")
    )

    # Asks GitHub who a person is. Tests pass a fake; the real one needs the OAuth app's keys
    check_github = verify_github or real_verifier(
        settings.get("GITHUB_OAUTH_CLIENT_ID"),
        settings.get("GITHUB_OAUTH_CLIENT_SECRET"),
    )

    # Runs after an approval. By default: the real one, which talks to GitHub
    # Long-term memory (D41). The real one is built on first use and may be down
    get_memories = memories or (lambda: real_memories(settings))
    real = (
        Executor(url, real_hub, ttl, memories=get_memories) if execute is None else None
    )
    run_execution = execute or real
    assert run_execution is not None
    # Finishes executions a restart interrupted (D39). A test that injects its own
    # `execute` has no worker unless it also passes the executor to resume with
    resuming = resumer or real

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(url)
        worker = (
            ResumeWorker(resuming.unfinished, resuming.resume, resume_interval_seconds)
            if resuming
            else None
        )
        if worker:
            worker.start()
        try:
            yield
        finally:
            if worker:
                worker.stop()

    app = FastAPI(title="PipelineMedic", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)

    def needs(roles: set[str]) -> Callable[..., User]:
        def check(
            request: Request,
            credentials: Annotated[
                HTTPAuthorizationCredentials | None, Depends(bearer)
            ],
        ) -> User:
            where = {"method": request.method, "path": request.url.path}
            with connect(url) as connection:
                row = (
                    store.find_user(connection, credentials.credentials)
                    if credentials
                    else None
                )
                if row is None:
                    reason = "missing" if credentials is None else "invalid"
                    store.audit(
                        connection,
                        "auth.failed",
                        actor=store.UNKNOWN,
                        reason=reason,
                        **where,
                    )
                elif row["role"] not in roles:
                    store.audit(
                        connection,
                        "auth.forbidden",
                        actor=row["name"],
                        role=row["role"],
                        needs=sorted(roles),
                        **where,
                    )
            # Raised after the block, so that the audit row is committed first
            if row is None:
                raise HTTPException(
                    status_code=401,
                    detail="a valid token is required",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            if row["role"] not in roles:
                raise HTTPException(status_code=403, detail="your role cannot do this")
            return User(row["id"], row["name"], row["role"], row["via"])

        return check

    reader = Depends(needs(READ))
    investigator = Depends(needs(INVESTIGATE))
    decider = Depends(needs(DECIDE))
    admin = Depends(needs(ADMIN))

    def refused(refusal: Refusal) -> HTTPException:
        detail = {"code": refusal.code, "message": refusal.message}
        return HTTPException(status_code=refusal.status, detail=detail)

    # Plain "def" endpoints: FastAPI runs them in worker threads, so a slow agent
    # run does not block the other requests.
    @app.post("/incidents", status_code=201)
    def create_incident(
        body: NewIncident, user: Annotated[User, investigator]
    ) -> IncidentSummary:
        with connect(url) as connection:
            incident_id = store.create_incident(connection, body.pr_number, user.id)
            store.audit(
                connection,
                "incident.created",
                incident_id,
                actor=user.name,
                pr=body.pr_number,
            )
            store.audit(connection, "diagnosis.started", incident_id, actor=user.name)
        _diagnose(incident_id, body.pr_number, user)
        return _get(incident_id, user, audited=False)

    # Before a new incident: is there one for this PR at its current commit already?
    # The dashboard warns on it; creating one anyway stays possible (a re-run of an
    # old one is a different thing, with its own approval)
    @app.get("/pull-requests/{pr_number}/incidents")
    def pull_request_incidents(
        pr_number: Annotated[int, Path(gt=0)], user: Annotated[User, reader]
    ) -> DuplicateCheck:
        try:
            head: str | None = live_head(pr_number)
        except Exception as error:  # noqa: BLE001 - no answer means no warning, not an error
            logger.warning("duplicate check: no head commit (%s)", type(error).__name__)
            head = None
        with connect(url) as connection:
            rows = store.incidents_for_pr(connection, pr_number)
            store.audit(
                connection,
                "incident.duplicate_checked",
                actor=user.name,
                pr=pr_number,
            )
        incidents = [IncidentSummary(**row) for row in rows]
        same = [i for i in incidents if head is not None and i.head_sha == head]
        return DuplicateCheck(
            pr_number=pr_number, head_sha=head, incidents=incidents, duplicates=same
        )

    @app.get("/incidents")
    def list_incidents(
        user: Annotated[User, reader],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[IncidentSummary]:
        with connect(url) as connection:
            store.audit(
                connection,
                "incident.listed",
                actor=user.name,
                limit=limit,
                offset=offset,
            )
            rows = store.list_incidents(connection, limit, offset)
        return [IncidentSummary(**row) for row in rows]

    @app.get("/incidents/{incident_id}")
    def get_incident(
        incident_id: UUID, user: Annotated[User, reader]
    ) -> IncidentDetail:
        return _get(incident_id, user, audited=True)

    # Sign in with GitHub (D38). No token needed: the proof is GitHub's own answer
    # about the access token, never what the dashboard says about the person
    @app.post("/auth/github", status_code=201)
    def github_sign_in(body: GitHubSignIn) -> SessionOut:
        try:
            identity = check_github(body.access_token)
        except GitHubUnavailable:
            raise HTTPException(
                status_code=502, detail="GitHub could not be asked"
            ) from None
        with connect(url) as connection:
            row = None
            if identity is None:
                store.audit(
                    connection,
                    "auth.failed",
                    actor=store.UNKNOWN,
                    reason="github_token",
                )
            else:
                row = store.find_user_by_github(connection, identity.id)
                if row is None:
                    store.audit(
                        connection,
                        "auth.github_refused",
                        actor=store.UNKNOWN,
                        github_login=identity.login,
                    )
                else:
                    session = store.create_session(connection, row["id"])
                    store.audit(
                        connection,
                        "auth.github_login",
                        actor=row["name"],
                        github_login=identity.login,
                    )
        # Raised after the block, so that the audit row is committed first
        if identity is None:
            raise HTTPException(
                status_code=401, detail="GitHub did not accept the token"
            )
        if row is None:
            raise HTTPException(
                status_code=403,
                detail="this GitHub account is not linked to a PipelineMedic user",
            )
        return SessionOut(
            session_token=session["token"],
            expires_at=session["expires_at"],
            name=row["name"],
            role=row["role"],
        )

    # Ends the session on the server too, so a copied cookie stops working
    @app.post("/auth/logout", status_code=204)
    def sign_out(
        user: Annotated[User, reader],
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Response:
        with connect(url) as connection:
            if credentials:
                store.delete_session(connection, credentials.credentials)
            store.audit(connection, "auth.logout", actor=user.name)
        return Response(status_code=204)

    # Lets the dashboard hide buttons that this role cannot use. Only a hint:
    # every endpoint still checks the role itself
    @app.get("/me")
    def me(user: Annotated[User, reader]) -> MeOut:
        with connect(url) as connection:
            store.audit(connection, "session.checked", actor=user.name)
        return MeOut(name=user.name, role=user.role, via=user.via)

    # Numbers for the Ops page (D54). Any signed-in role may read them: they hold
    # counts, times and model names, no log or code
    @app.get("/ops/summary")
    def ops_summary(user: Annotated[User, reader]) -> dict[str, Any]:
        with connect(url) as connection:
            store.audit(connection, "ops.viewed", actor=user.name)
        return metrics.summary(url)

    # The same numbers for Prometheus. Only from this machine, and not through a
    # proxy: a request that carries proxy headers is refused even from 127.0.0.1
    @app.get("/metrics", include_in_schema=False)
    def prometheus(request: Request) -> Response:
        if not _is_local(request):
            with connect(url) as connection:
                store.audit(
                    connection,
                    "metrics.refused",
                    actor=store.UNKNOWN,
                    client=_client(request),
                )
            raise HTTPException(status_code=403, detail="metrics are local only")
        registry = CollectorRegistry()
        registry.register(metrics.Collector(url))
        try:
            body = generate_latest(registry)
        except psycopg.Error:
            raise HTTPException(
                status_code=503, detail="database unavailable"
            ) from None
        return Response(body, media_type=CONTENT_TYPE_LATEST)

    # Memory, for admins (D41). Every look and every delete is audited, without the text
    @app.get("/memories")
    def list_memories(user: Annotated[User, admin]) -> list[MemoryOut]:
        try:
            items = get_memories().list(MEMORY_LIST_LIMIT)
        except Exception:  # noqa: BLE001 - any trouble means "not available"
            raise HTTPException(
                status_code=503, detail="memory is not available"
            ) from None
        with connect(url) as connection:
            store.audit(connection, "memory.listed", actor=user.name, count=len(items))
        return [_memory_out(i) for i in items]

    @app.delete("/memories/{memory_id}", status_code=204)
    def delete_memory(memory_id: UUID, user: Annotated[User, admin]) -> Response:
        try:
            gone = get_memories().delete(str(memory_id))
        except Exception:  # noqa: BLE001
            raise HTTPException(
                status_code=503, detail="memory is not available"
            ) from None
        if gone is None:
            raise HTTPException(status_code=404, detail="no such memory")
        with connect(url) as connection:
            store.audit(
                connection,
                "memory.deleted",
                actor=user.name,
                memory_id=gone.id,
                incident=gone.metadata.get("incident_id"),
            )
        return Response(status_code=204)

    @app.get("/incidents/{incident_id}/audit")
    def get_incident_audit(
        incident_id: UUID, user: Annotated[User, reader]
    ) -> list[AuditEntryOut]:
        with connect(url) as connection:
            if store.get_incident(connection, incident_id) is None:
                raise HTTPException(status_code=404, detail="incident not found")
            store.audit(
                connection, "incident.audit_viewed", incident_id, actor=user.name
            )
            rows = store.incident_audit(connection, incident_id)
        return [AuditEntryOut(**row) for row in rows]

    # Server-Sent Events. Needs a token like everything else, so a browser must
    # go through the dashboard's server, which holds the token (D33). Opening a
    # stream is audited once; what it sends is read from the database only
    @app.get("/incidents/{incident_id}/events")
    def incident_events(
        incident_id: UUID,
        user: Annotated[User, reader],
        after: Annotated[int | None, Query(ge=0)] = None,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        with connect(url) as connection:
            if store.get_incident(connection, incident_id) is None:
                raise HTTPException(status_code=404, detail="incident not found")
            store.audit(
                connection, "incident.events_opened", incident_id, actor=user.name
            )
        # A reconnecting browser says where it stopped; a new one gets only what
        # happens from now on (the page it already has holds the rest)
        resume = (
            int(last_event_id)
            if last_event_id and last_event_id.isdigit()
            else after
            if after is not None
            else None
        )
        start = events.latest_audit_id(url, incident_id) if resume is None else resume
        stream = events.event_stream(
            url,
            incident_id,
            start,
            poll_seconds=events_poll_seconds,
            lifetime_seconds=events_lifetime_seconds,
        )
        return StreamingResponse(
            stream,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/incidents/{incident_id}/approve")
    def approve_proposal(
        incident_id: UUID,
        body: Approve,
        response: Response,
        background: BackgroundTasks,
        user: Annotated[User, decider],
    ) -> DecisionOut:
        with connect(url) as connection:
            result = approvals.approve(
                connection,
                incident_id,
                body.proposal_id,
                body.proposal_hash,
                user,
                ttl,
                live_head,
            )
        if isinstance(result, Refusal):
            raise refused(result)
        decision, is_new = result
        # After the response, and also on a repeat: the executor runs once per
        # incident, so a repeat only retries an execution that failed early
        background.add_task(run_execution, incident_id)
        # The same approval a second time is not a new one
        response.status_code = 201 if is_new else 200
        return DecisionOut(**decision)

    @app.post("/incidents/{incident_id}/reject")
    def reject_proposal(
        incident_id: UUID,
        body: Reject,
        response: Response,
        user: Annotated[User, decider],
    ) -> DecisionOut:
        with connect(url) as connection:
            result = approvals.reject(connection, incident_id, body.reason, user)
        if isinstance(result, Refusal):
            raise refused(result)
        decision, is_new = result
        response.status_code = 201 if is_new else 200
        return DecisionOut(**decision)

    # Runs the agent for an incident that is "running" and stores what it finds.
    # Shared by a new incident and a re-run, so both leave the same audit trail
    def _diagnose(incident_id: UUID, pr_number: int, user: User) -> None:
        try:
            record = diagnose(pr_number)
            with connect(url) as connection:
                proposal_id = store.add_proposal(
                    connection, incident_id, record, user.id
                )
                store.add_model_calls(
                    connection, incident_id, proposal_id, record.get("model_calls", [])
                )
                store.finish_incident(
                    connection,
                    incident_id,
                    record["outcome"],
                    record["reason"],
                    record["head_sha"],
                    store.reason_code_of(record),
                )
                store.audit(
                    connection,
                    "proposal.stored",
                    incident_id,
                    actor=user.name,
                    proposal_id=str(proposal_id),
                    outcome=record["outcome"],
                    reason_code=store.reason_code_of(record),
                    runbook_id=record["runbook_id"],
                    diff_sha256=store.diff_hash(record["proposal"]),
                )
                store.audit(
                    connection,
                    "diagnosis.finished",
                    incident_id,
                    actor=user.name,
                    outcome=record["outcome"],
                )
        except Exception as error:  # noqa: BLE001 - any failure is recorded
            # Only the type: the message could hold text from a log or a model
            name = type(error).__name__
            logger.error("diagnosis of incident %s failed: %s", incident_id, name)
            with connect(url) as connection:
                store.finish_incident(
                    connection,
                    incident_id,
                    "failed",
                    f"agent failed ({name})",
                    None,
                    "agent_failed",
                )
                store.audit(
                    connection,
                    "diagnosis.failed",
                    incident_id,
                    actor=user.name,
                    error=name,
                )
            raise HTTPException(
                status_code=502,
                detail={"incident_id": str(incident_id), "status": "failed"},
            ) from None

    @app.post("/incidents/{incident_id}/rerun")
    def rerun_incident(
        incident_id: UUID, user: Annotated[User, investigator]
    ) -> IncidentDetail:
        with connect(url) as connection:
            started = rerun.start(connection, incident_id, user, ttl)
        if isinstance(started, Refusal):
            raise refused(started)
        # The agent reads the PR's newest commit itself (D26), so the new proposal
        # is for the code as it is now
        _diagnose(incident_id, started, user)
        return _get(incident_id, user, audited=False)

    def _get(incident_id: UUID, user: User, *, audited: bool) -> IncidentDetail:
        with connect(url) as connection:
            # One snapshot, so the incident, its proposals and its execution agree
            connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            incident = store.get_incident(connection, incident_id, ttl)
            if audited:
                action = "incident.viewed" if incident else "incident.not_found"
                store.audit(
                    connection,
                    action,
                    incident_id if incident else None,
                    actor=user.name,
                )
        if incident is None:
            raise HTTPException(status_code=404, detail="incident not found")
        return IncidentDetail(**incident)

    return app


def _memory_out(item: MemoryItem) -> MemoryOut:
    meta = item.metadata

    def text(key: str) -> str | None:
        value = meta.get(key)
        return value if isinstance(value, str) else None

    return MemoryOut(
        id=item.id,
        text=item.text,
        incident_id=text("incident_id"),
        runbook_id=text("runbook_id"),
        service=text("service"),
        approver=text("approver"),
        created_at=item.created_at,
    )
