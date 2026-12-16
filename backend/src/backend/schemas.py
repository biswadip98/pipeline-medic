"""What goes in and out of the API."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from agent.reasons import REASONS
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
)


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
    # Why there is no fix, as a code (D61); None for a proposed fix
    reason_code: str | None = None
    created_by: str | None
    # The runbook of the newest proposal, so that a list can show it
    runbook_id: str | None = None
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def reason_label(self) -> str | None:
        return REASONS.get(self.reason_code) if self.reason_code else None


class ProposalOut(BaseModel):
    id: UUID
    outcome: str
    status: str
    reason: str
    reason_code: str | None = None
    runbook_id: str | None
    head_sha: str
    proposal: dict[str, Any] | None
    diff_sha256: str | None
    guardrail_failures: list[str]
    matches: list[dict[str, Any]]
    files_read: list[str]
    # What memory offered while diagnosing (D41): hints, scored, with the incident they came from
    past_incidents: list[dict[str, Any]] = []
    # The agent run's trace in Phoenix (`make traces`); None for runs before D51
    trace_id: str | None = None
    created_at: datetime
    # When the window to approve this proposal ends, and whether it already has
    expires_at: datetime | None = None
    expired: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def reason_label(self) -> str | None:
        return REASONS.get(self.reason_code) if self.reason_code else None


class DuplicateCheck(BaseModel):
    """What the dashboard asks before it creates an incident for a PR."""

    pr_number: int
    # The PR's commit right now; None when GitHub could not be asked
    head_sha: str | None
    incidents: list[IncidentSummary]
    # The incidents that are for this very commit
    duplicates: list[IncidentSummary]


class DecisionOut(BaseModel):
    id: UUID
    proposal_id: UUID
    incident_id: UUID
    decision: str
    approver: str
    approver_role: str
    proposal_hash: str
    head_sha: str
    reason: str
    created_at: datetime


class ExecutionOut(BaseModel):
    id: UUID
    status: str
    branch: str
    pr_number: int | None
    pr_url: str | None
    fix_sha: str | None
    ci_state: str | None
    error_code: str | None
    merge_sha: str | None = None
    target_ci_state: str | None = None
    created_at: datetime
    updated_at: datetime


class ModelCallOut(BaseModel):
    id: int
    proposal_id: UUID
    provider: str
    model: str
    attempt: int
    ok: bool
    prompt_tokens: int | None
    completion_tokens: int | None
    latency_ms: int
    # Estimated, from the price table; None when the model has no price
    cost_usd: float | None
    created_at: datetime


class UsageOut(BaseModel):
    calls: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    cost_usd: float | None
    unpriced_calls: int


class IncidentDetail(IncidentSummary):
    proposals: list[ProposalOut]
    model_calls: list[ModelCallOut] = []
    usage: UsageOut | None = None
    decisions: list[DecisionOut]
    execution: ExecutionOut | None = None


class MeOut(BaseModel):
    name: str
    role: str
    via: str


class AuditEntryOut(BaseModel):
    id: int
    time: datetime
    actor: str
    action: str
    details: dict[str, Any]


class Approve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: UUID
    # The sha256 of the diff the approver was shown (see diff_sha256)
    proposal_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Reject(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class GitHubSignIn(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    # GitHub's own token; the API uses it once, to ask GitHub who it belongs to
    access_token: Annotated[str, StringConstraints(min_length=1, max_length=255)]


class SessionOut(BaseModel):
    session_token: str
    expires_at: datetime
    name: str
    role: str


class MemoryOut(BaseModel):
    id: str
    text: str
    incident_id: str | None = None
    runbook_id: str | None = None
    service: str | None = None
    approver: str | None = None
    created_at: str | None = None
