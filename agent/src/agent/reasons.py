"""Why a run did not end in a fix, as a short code a person (and a chart) can use.

The free-text reason says the details; the code says the kind. A new kind is added
here and nowhere else, so the dashboard and the backend never invent their own.
"""

# What each code means, in the words the dashboard shows
REASONS: dict[str, str] = {
    "no_failed_run": "The PR has no failed CI run (already fixed, or CI has not run)",
    "no_match": "No runbook fits this failure",
    "flaky": "The test looks flaky: no runbook covers it",
    "cap": "The model call limit for this incident was reached",
    "model_error": "The model failed or gave no valid answer",
    "model_escalated": "The model decided to hand this over to a human",
    "guardrail": "The proposed fix failed a safety check",
    "evidence_error": "The evidence could not be collected",
    "search_error": "The runbook search failed",
    "agent_failed": "The agent crashed before it could answer",
    "unknown": "No reason code was recorded (older record or older agent)",
}


def valid_code(code: object) -> str:
    """A code from another system is data: anything unknown becomes "unknown"."""
    return code if isinstance(code, str) and code in REASONS else "unknown"
