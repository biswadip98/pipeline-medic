"""The API. There is no approval or execution here (M5): it only starts the agent,
keeps what it found, and writes down every action."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from agent.propose import load_settings
from agent.rag.store import DEFAULT_URL
from fastapi import FastAPI, HTTPException, Query

from backend import store
from backend.db import connect, init_db
from backend.runner import Diagnose, run_agent
from backend.schemas import IncidentDetail, IncidentSummary, NewIncident

logger = logging.getLogger(__name__)


def create_app(
    database_url: str | None = None, diagnose: Diagnose = run_agent
) -> FastAPI:
    url = database_url or load_settings().get("DATABASE_URL") or DEFAULT_URL

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(url)
        yield

    app = FastAPI(title="PipelineMedic", lifespan=lifespan)

    # Plain "def" endpoints: FastAPI runs them in worker threads, so a slow agent
    # run does not block the other requests.
    @app.post("/incidents", status_code=201)
    def create_incident(body: NewIncident) -> IncidentSummary:
        with connect(url) as connection:
            incident_id = store.create_incident(connection, body.pr_number)
            store.audit(connection, "incident.created", incident_id, pr=body.pr_number)
            store.audit(connection, "diagnosis.started", incident_id)
        try:
            record = diagnose(body.pr_number)
            with connect(url) as connection:
                proposal_id = store.add_proposal(connection, incident_id, record)
                store.finish_incident(
                    connection,
                    incident_id,
                    record["outcome"],
                    record["reason"],
                    record["head_sha"],
                )
                store.audit(
                    connection,
                    "proposal.stored",
                    incident_id,
                    proposal_id=str(proposal_id),
                    outcome=record["outcome"],
                    runbook_id=record["runbook_id"],
                    diff_sha256=store.diff_hash(record["proposal"]),
                )
                store.audit(
                    connection,
                    "diagnosis.finished",
                    incident_id,
                    outcome=record["outcome"],
                )
        except Exception as error:  # noqa: BLE001 - any failure is recorded
            # Only the type: the message could hold text from a log or a model
            name = type(error).__name__
            logger.error("diagnosis of incident %s failed: %s", incident_id, name)
            with connect(url) as connection:
                store.finish_incident(
                    connection, incident_id, "failed", f"agent failed ({name})", None
                )
                store.audit(connection, "diagnosis.failed", incident_id, error=name)
            raise HTTPException(
                status_code=502,
                detail={"incident_id": str(incident_id), "status": "failed"},
            ) from None
        return _get(incident_id, audited=False)

    @app.get("/incidents")
    def list_incidents(
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[IncidentSummary]:
        with connect(url) as connection:
            store.audit(connection, "incident.listed", limit=limit, offset=offset)
            rows = store.list_incidents(connection, limit, offset)
        return [IncidentSummary(**row) for row in rows]

    @app.get("/incidents/{incident_id}")
    def get_incident(incident_id: UUID) -> IncidentDetail:
        return _get(incident_id, audited=True)

    def _get(incident_id: UUID, *, audited: bool) -> IncidentDetail:
        with connect(url) as connection:
            incident = store.get_incident(connection, incident_id)
            if audited:
                action = "incident.viewed" if incident else "incident.not_found"
                store.audit(connection, action, incident_id if incident else None)
        if incident is None:
            raise HTTPException(status_code=404, detail="incident not found")
        return IncidentDetail(**incident)

    return app
