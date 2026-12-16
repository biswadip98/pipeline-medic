"""The only shape of answer we accept from a model."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Proposal(BaseModel):
    # strict: no silent conversion, such as the text "false" becoming False
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    root_cause: str = Field(min_length=1)
    runbook_id: str = Field(pattern=r"^(RB-[0-9]{3}|none)$")
    fix_diff: str
    files_changed: list[str]
    confidence: float = Field(ge=0, le=1)
    escalate: bool
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        if self.runbook_id == "none" and not self.escalate:
            raise ValueError("without a runbook, escalate must be true")
        has_fix = bool(self.fix_diff.strip()) or bool(self.files_changed)
        if self.escalate and has_fix:
            raise ValueError("an escalation must not carry a fix")
        if not self.escalate and not (self.fix_diff.strip() and self.files_changed):
            raise ValueError("a fix needs both fix_diff and files_changed")
        return self


class Escalation(Proposal):
    """An escalation made by the app, not by the model, with the reason's code.

    Only the app builds this (the model's reply is parsed as a plain Proposal), so a
    code can never come from model text.
    """

    # Not part of the dumped proposal: the code is stored beside it, not inside it
    code: str = Field(default="model_error", exclude=True)


def escalation(reason: str, code: str = "model_error") -> Proposal:
    """The safe answer when there is no usable one: hand over to a human."""
    return Escalation(
        code=code,
        root_cause="unknown",
        runbook_id="none",
        fix_diff="",
        files_changed=[],
        confidence=0.0,
        escalate=True,
        reason=reason,
    )
