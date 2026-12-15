"""What the backend sends to /invocations (D59)."""

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class PastHint(BaseModel):
    """One past incident, picked by the backend from long-term memory (mem0)."""

    model_config = ConfigDict(extra="forbid")

    memory_id: str = Field(max_length=100)
    score: float = Field(ge=0, le=1)
    incident_id: str | None = Field(default=None, max_length=100)
    runbook_id: str | None = Field(default=None, max_length=20)
    service: str | None = Field(default=None, max_length=100)
    text: str = Field(max_length=2000)


class Invocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pr_number: int = Field(strict=True, gt=0)
    # A one-hour installation token, read-only (390 characters today; GitHub may grow it). SecretStr keeps it out of any repr
    github_token: SecretStr = Field(min_length=20, max_length=1024)
    past_incidents: list[PastHint] = Field(default_factory=list, max_length=5)
