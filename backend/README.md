# Backend

A FastAPI service with Postgres. It starts the agent for a failed pull request,
keeps what the agent found, and writes every action to an audit log.
It can record an approval or a rejection, but **there is no execution yet** (M5):
nothing is applied, merged or re-run.

```sh
make api        # starts the database, then the API on http://127.0.0.1:8000
```

Open http://127.0.0.1:8000/docs to try it. It uses the same `.env` and database as
the agent, so `LLM_PROVIDER=mock` means no model is asked.

| Request | What it does |
|---|---|
| `POST /incidents` `{"pr_number": 8}` | investigator or above: runs the agent (about 20 seconds), stores the result, returns the incident |
| `GET /incidents?limit=50&offset=0` | any role. Newest first |
| `GET /incidents/{id}` | any role. The incident, its proposals and decisions |
| `POST /incidents/{id}/approve` `{"proposal_id", "proposal_hash"}` | approver only (see below) |
| `POST /incidents/{id}/reject` `{"reason"}` | approver only. Rejects the incident's newest proposal |
| `POST /incidents/{id}/rerun` | investigator or above. Runs the agent again on the same incident (D42) |

## Users and tokens

Every request needs `Authorization: Bearer <token>`. Make a user on the machine that
runs the database (there is no endpoint for it, so the first admin can exist):

```sh
uv run medic-admin create-user --name ada --role admin   # prints the token once
uv run medic-admin rotate-token --name ada               # old token stops working, new one printed once
uv run medic-admin link-github --name ada --github <login>  # lets ada sign in with GitHub
```

Roles: `viewer` (read), `investigator` (also start incidents), `approver` (also
approve and reject), `admin`. Approving needs exactly `approver`: an admin manages
users and does not sign off fixes. A token is kept only as a hash, so a lost one
cannot be shown again; make a new user. The GitHub login in M4 will map to these
same roles (D31).

## Approving

`proposal_hash` is the `diff_sha256` of the proposal the approver was shown. The
approval is refused (`409`, with a `code`) unless **all** of this holds:

1. the proposal is `proposed`, not yet decided (`not_proposed`)
2. the hash is the hash of the stored diff (`hash_mismatch`)
3. the approver is not the person who started the incident, nor who asked for this
   run (`403 own_incident`)
4. the proposal is younger than `APPROVAL_TTL_MINUTES`, default 30 (`expired`)
5. the PR's newest commit, asked of GitHub now through the MCP tool, is still the
   commit the proposal was made for (`pr_changed`; `502 head_unavailable` if GitHub
   cannot be asked, because then nothing is approved)

**Run again (D42).** A proposal whose window ended, or that a person declined, cannot
come back. `POST /incidents/{id}/rerun` runs the agent again on the same incident at
the PR's current commit and stores a new proposal, which needs its own approval. It
is refused (`409 not_rerunnable`) unless the newest proposal is expired, the incident
is `declined`, or the last run `failed`, and always once an execution exists. The old
open proposal becomes `superseded`. Two re-runs at once make one (`409 running`).
Each proposal in `GET /incidents/{id}` carries `expires_at` and `expired`.

Approving a proposal that is already approved returns the same approval (`200`
instead of `201`). A refused attempt is audited too.

## Tables

- `users`: name, role and the hash of the token.
- `incidents`: one per `POST`, with who started it. `status` is `running`, then
  `proposed`, `escalated`, `rejected` (the guardrail refused the fix) or `failed`
  (the agent itself crashed); after a decision `approved` or `declined`. Asking about
  the same PR twice makes two incidents.
- `approvals`: one decision per proposal: who, their role, the hash and commit it
  was for, and a reason when rejecting.
- `proposals`: one per agent run, even an escalation. Holds the commit the run was
  made for (`head_sha`), the model's `Proposal`, the guardrail failures and
  `diff_sha256`, a fingerprint of the exact diff that an approval is bound to (D5).
  Its `status` is `proposed`, `escalated`, `blocked` (guardrail), `approved` or
  `rejected` (by a person).
- `audit_log`: who did what and when. Written in the same transaction as the action,
  so if it cannot be written the action does not happen. It is append-only: a
  database trigger refuses `UPDATE`, `DELETE` and `TRUNCATE`.

The actor is the user's name, or `unknown` when the token was missing or wrong.
Reading is audited too (`incident.listed`, `incident.viewed`, `incident.not_found`).
Actions: `incident.created`, `diagnosis.started`, `proposal.stored`,
`diagnosis.finished`, `diagnosis.failed`, `proposal.approved`,
`proposal.approval_repeated`, `proposal.rejected`, `proposal.rejection_repeated`,
`approval.refused`, `rejection.refused`, `auth.failed`, `auth.forbidden`,
`user.created`. A rejection's reason is stored in `approvals`, not copied to the log.

The tables are created at startup if they are missing, and the columns added in
M3-2 are added to older databases. There is no migration tool yet, so any other
change to a column needs a manual step.

## Execution (D32)

Approving a proposal starts the executor in the background. It is plain code, not
the model: it acts as the GitHub App (`GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID`,
`GITHUB_APP_PRIVATE_KEY_PATH` in `.env`; keep the key file outside the repo), on
`biswadip98/shoplite` only. It fetches the approved commit, checks the diff hash
again, applies the diff, makes lockfiles if a manifest changed, pushes
`fix/incident-<id>`, opens a PR into the broken PR's branch and polls its CI.
`GET /incidents/{id}` shows the `execution`. Approving again retries a run that
failed before opening a PR; it never opens a second one. Extra audit actions:
`execution.started`, `.cloned`, `.diff_applied`, `.lockfiles_made`, `.pushed`,
`.pr_opened`, `.verified`, `.failed`, `.ci_unresolved`, `.skipped`, `.refused`.

## Tests

`make test` needs the database (`make db-up`). Each test gets its own copy of an
empty schema, dropped afterwards, so your data is never touched. Without Docker the
database tests are skipped on your machine and fail in CI.

## Limits
- The CI watch runs inside the server process. If the server stops meanwhile, the
  execution stays `fix_pr_opened` and is not picked up again.
- Tokens never expire and there is no way to revoke one except deleting the user's
  row. The API speaks plain HTTP: keep it on `127.0.0.1` until M4.
- The table owner can still drop the audit triggers. A separate database role for
  the app fixes that, later.
- `POST /incidents` waits for the agent. Two requests at once are fine (the model
  call cap still holds), but there is no queue.
- A failed run's error text is not stored, only its type, because it could carry
  text from a log or a model.
