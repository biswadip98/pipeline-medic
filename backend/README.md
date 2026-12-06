# Backend

A FastAPI service with Postgres. It starts the agent for a failed pull request,
keeps what the agent found, and writes every action to an audit log.
**There is no approval and no execution yet** (M5): it cannot change anything.

```sh
make api        # starts the database, then the API on http://127.0.0.1:8000
```

Open http://127.0.0.1:8000/docs to try it. It uses the same `.env` and database as
the agent, so `LLM_PROVIDER=mock` means no model is asked.

| Request | What it does |
|---|---|
| `POST /incidents` `{"pr_number": 8}` | runs the agent (about 20 seconds), stores the result, returns the incident |
| `GET /incidents?limit=50&offset=0` | newest first |
| `GET /incidents/{id}` | the incident and its proposals |

**There is no login yet (M4).** It listens on `127.0.0.1` only; anyone who can reach
it can start agent runs, which use GitHub and model calls (capped, D29). Never
expose it to a network.

## Tables

- `incidents`: one per `POST`. `status` is `running`, then `proposed`, `escalated`,
  `rejected` or `failed` (the agent itself crashed). Asking about the same PR twice
  makes two incidents.
- `proposals`: one per agent run, even an escalation. Holds the commit the run was
  made for (`head_sha`), the model's `Proposal`, the guardrail failures and
  `diff_sha256`, a fingerprint of the exact diff that an approval will be bound to (D5).
- `audit_log`: who did what and when. Written in the same transaction as the action,
  so if it cannot be written the action does not happen. It is append-only: a
  database trigger refuses `UPDATE`, `DELETE` and `TRUNCATE`.

Reading is audited too (`incident.listed`, `incident.viewed`, `incident.not_found`).
Actions: `incident.created`, `diagnosis.started`, `proposal.stored`,
`diagnosis.finished`, `diagnosis.failed`.

The tables are created at startup if they are missing. There is no migration tool
yet, so a later change to a column needs a manual step.

## Tests

`make test` needs the database (`make db-up`). Each test gets its own copy of an
empty schema, dropped afterwards, so your data is never touched. Without Docker the
database tests are skipped on your machine and fail in CI.

## Limits
- The table owner can still drop the audit triggers. A separate database role for
  the app fixes that, later.
- `POST /incidents` waits for the agent. Two requests at once are fine (the model
  call cap still holds), but there is no queue.
- A failed run's error text is not stored, only its type, because it could carry
  text from a log or a model.
