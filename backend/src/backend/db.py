"""The database: seven tables, created if they are missing."""

import psycopg
from psycopg.rows import dict_row

ROLES = ("viewer", "investigator", "approver", "admin")
# "rejected" is the guardrail refusing the fix; "declined" is a person refusing it
STATUSES = (
    "running",
    "proposed",
    "escalated",
    "rejected",
    "failed",
    "approved",
    "declined",
    "executing",
    "fix_pr_opened",
    "verified",
    "merging",
    "resolved",
    "failed_after_merge",
)
# verified = the fix PR's CI is green; then the app merges it (D40). resolved = the
# broken PR's CI is green on its new head; failed_after_merge = it is red, a human decides
EXECUTION_STATUSES = (
    "executing",
    "fix_pr_opened",
    "verified",
    "merging",
    "resolved",
    "failed",
    "failed_after_merge",
)
# A proposal's own state. "blocked" is the guardrail, "rejected" is a person,
# "superseded" is an old one that a re-run replaced (it can never be approved)
PROPOSAL_STATUSES = (
    "proposed",
    "escalated",
    "blocked",
    "approved",
    "rejected",
    "superseded",
)

SCHEMA = f"""
-- Only the hash of a token is kept, so a database leak gives no way in
CREATE TABLE IF NOT EXISTS users (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL UNIQUE,
    role        text NOT NULL CHECK (role IN {ROLES}),
    token_hash  text NOT NULL UNIQUE,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Sign in with GitHub (D38): the numeric id is what is trusted, because a login
-- name can be renamed and then taken by someone else
ALTER TABLE users ADD COLUMN IF NOT EXISTS github_id bigint UNIQUE;
ALTER TABLE users ADD COLUMN IF NOT EXISTS github_login text;

-- A session is a random token that expires; only its hash is kept, like an API token
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  text PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  timestamptz NOT NULL DEFAULT now(),
    expires_at  timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS incidents (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    pr_number   integer NOT NULL CHECK (pr_number > 0),
    head_sha    text,
    status      text NOT NULL CHECK (status IN {STATUSES}),
    reason      text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- One row per agent run. A run that ends in an escalation has one too.
CREATE TABLE IF NOT EXISTS proposals (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id         uuid NOT NULL REFERENCES incidents(id),
    outcome             text NOT NULL CHECK (outcome IN ('proposed', 'escalated', 'rejected')),
    reason              text NOT NULL,
    runbook_id          text,
    head_sha            text NOT NULL,
    proposal            jsonb,
    diff_sha256         text,
    guardrail_failures  jsonb NOT NULL,
    matches             jsonb NOT NULL,
    files_read          jsonb NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS proposals_incident ON proposals(incident_id);

-- Databases made before M3-2 have no such columns, and no migration tool yet
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS created_by uuid REFERENCES users(id);
ALTER TABLE incidents DROP CONSTRAINT IF EXISTS incidents_status_check;
ALTER TABLE incidents ADD CONSTRAINT incidents_status_check CHECK (status IN {STATUSES});
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS status text;
UPDATE proposals SET status = CASE outcome WHEN 'rejected' THEN 'blocked' ELSE outcome END
    WHERE status IS NULL;
ALTER TABLE proposals ALTER COLUMN status SET NOT NULL;
ALTER TABLE proposals DROP CONSTRAINT IF EXISTS proposals_status_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_status_check CHECK (status IN {PROPOSAL_STATUSES});

-- What the agent recalled from memory, and the failure signature it searched with (D41)
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS signature text;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS past_incidents jsonb NOT NULL DEFAULT '[]';

-- The id of the agent run's trace in Phoenix (D51). Not part of what an approval
-- binds to: looking at a trace never changes what was proposed
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS trace_id text;

-- Who asked for this agent run. A re-run can be asked by someone else than the
-- incident's creator, and four-eyes must hold for them too
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS requested_by uuid REFERENCES users(id);

-- Why a run did not end in a fix: a code from agent.reasons (D61). NULL for a proposed
-- fix and for rows made before this column existed
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS reason_code text;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS reason_code text;

-- One row per model call the agent made for a proposal (D54): tokens, time and
-- estimated cost, kept for the metrics. cost_usd is NULL when no price is known
CREATE TABLE IF NOT EXISTS model_calls (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id       uuid NOT NULL REFERENCES incidents(id),
    proposal_id       uuid NOT NULL REFERENCES proposals(id),
    provider          text NOT NULL,
    model             text NOT NULL,
    attempt           integer NOT NULL,
    ok                boolean NOT NULL,
    prompt_tokens     integer,
    completion_tokens integer,
    latency_ms        integer NOT NULL,
    cost_usd          numeric(12, 6),
    created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS model_calls_incident ON model_calls(incident_id);
CREATE INDEX IF NOT EXISTS model_calls_time ON model_calls(created_at);

-- One decision per proposal. The UNIQUE is the last guard against two approvals
CREATE TABLE IF NOT EXISTS approvals (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    proposal_id    uuid NOT NULL UNIQUE REFERENCES proposals(id),
    incident_id    uuid NOT NULL REFERENCES incidents(id),
    decision       text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    approver_id    uuid NOT NULL REFERENCES users(id),
    approver_role  text NOT NULL,
    proposal_hash  text NOT NULL,
    head_sha       text NOT NULL,
    reason         text NOT NULL DEFAULT '',
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- One execution per incident: the UNIQUE is what stops a second fix PR (D32)
CREATE TABLE IF NOT EXISTS executions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id  uuid NOT NULL UNIQUE REFERENCES incidents(id),
    proposal_id  uuid NOT NULL REFERENCES proposals(id),
    status       text NOT NULL CHECK (status IN {EXECUTION_STATUSES}),
    branch       text NOT NULL,
    pr_number    integer,
    pr_url       text,
    fix_sha      text,
    ci_state     text,
    error_code   text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- Databases made before M5-2: more statuses, and the merge's own columns
ALTER TABLE executions ADD COLUMN IF NOT EXISTS merge_sha text;
ALTER TABLE executions ADD COLUMN IF NOT EXISTS target_ci_state text;
ALTER TABLE executions DROP CONSTRAINT IF EXISTS executions_status_check;
ALTER TABLE executions ADD CONSTRAINT executions_status_check CHECK (status IN {EXECUTION_STATUSES});

CREATE TABLE IF NOT EXISTS audit_log (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    time         timestamptz NOT NULL DEFAULT now(),
    actor        text NOT NULL,  -- a user name, or "unknown" before a token is checked
    action       text NOT NULL,
    incident_id  uuid,
    details      jsonb NOT NULL DEFAULT '{{}}'
);

-- Append only: nobody edits history through SQL, not even by mistake
CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS audit_log_rows ON audit_log;
CREATE TRIGGER audit_log_rows BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
DROP TRIGGER IF EXISTS audit_log_truncate ON audit_log;
CREATE TRIGGER audit_log_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only();
"""


def connect(url: str) -> psycopg.Connection:
    """A connection whose rows are dicts. Leaving `with` commits, or rolls back."""
    return psycopg.connect(url, row_factory=dict_row)


def init_db(url: str) -> None:
    with connect(url) as connection:
        # One at a time: two servers starting together must not both create
        connection.execute("SELECT pg_advisory_xact_lock(7425)")
        connection.execute(SCHEMA)
