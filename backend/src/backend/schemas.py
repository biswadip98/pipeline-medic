"""What goes in and out of the API."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class NewIncident(BaseModel):
    # strict: "8" or 8.5 are refused instead of converted. Unknown fields too
    model_config = ConfigDict(strict=True, extra="forbid")

    pr_number: Annotated[int, Field(gt=0)]


class IncidentSummary(BaseModel):
    id: UUID
    pr_number: int
    head_sha: str | None
    status: str
    reason: str
    created_at: datetime
    updated_at: datetime


class ProposalOut(BaseModel):
    id: UUID
    outcome: str
    reason: str
    runbook_id: str | None
    head_sha: str
    proposal: dict[str, Any] | None
    diff_sha256: str | None
    guardrail_failures: list[str]
    matches: list[dict[str, Any]]
    files_read: list[str]
    created_at: datetime


class IncidentDetail(IncidentSummary):
    proposals: list[ProposalOut]
