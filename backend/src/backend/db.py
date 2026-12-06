"""The database: three tables, created if they are missing."""

import psycopg
from psycopg.rows import dict_row

STATUSES = ("running", "proposed", "escalated", "rejected", "failed")

SCHEMA = f"""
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

CREATE TABLE IF NOT EXISTS audit_log (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    time         timestamptz NOT NULL DEFAULT now(),
    actor        text NOT NULL,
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
