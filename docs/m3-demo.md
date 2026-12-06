# M3 demo: incident 0a74c1c1

One failure, fixed end to end through the API. Times are UTC, 2026-12-06, copied from
the `audit_log` table. Names: `bagha` is an investigator, `jetha` an approver,
`executor` is the application's own code (never the model).

**Incident** `0a74c1c1-a737-4cd5-aa72-5b5a95675a2d`
**Broken PR** shoplite #13 (head `2ae20704`), scenario `missing-env`
**Fix PR** shoplite #14 (fix commit `4a42dbbb`), branch `fix/incident-0a74c1c1-…`

## The story

1. **The failure.** PR #13 changes `services/orders/app/main.py` to read
   `ORDER_CURRENCY` with `os.environ[...]`. CI (`orders-ci`) goes red because the
   variable is not set in CI.
2. **Diagnosis, 05:36:07 to 05:36:30 (23 s).** `bagha` starts the incident. The agent
   reads the log and files through the read-only tools, matches runbook **RB-006**
   (missing environment variable) and proposes one line:
   ```diff
   -ORDER_CURRENCY = os.environ["ORDER_CURRENCY"]
   +ORDER_CURRENCY = os.getenv("ORDER_CURRENCY", "USD")
   ```
   The guardrail passed it (same runbook, one existing file under `services/`, tiny).
   The proposal's sha256 is `27d530ac…6f3f9b`.
3. **Review, 05:43:28 to 05:45:44.** `jetha` opens the incident four times and reads
   the diff.
4. **Approval, 05:47:27.** `jetha` approves that exact hash. The API checked: role
   `approver`, hash equals the stored diff, proposal younger than the TTL, PR still
   at head `2ae20704`, and `jetha` is not the person who started the incident.
5. **Execution, 05:47:29 to 05:47:36 (7 s).** The executor claims the incident, clones
   shoplite at `2ae20704`, applies the diff to `services/orders/app/main.py`, pushes
   `fix/incident-0a74c1c1-…` and opens **PR #14** with the broken branch as its base.
6. **Verification, 05:48:08.** CI on the fix commit is green. The incident becomes
   `verified` 32 s after the PR was opened.

## Audit log

| Time (UTC) | Actor | Action | Detail |
|---|---|---|---|
| 05:36:07.788 | bagha | incident.created | PR 13 |
| 05:36:07.788 | bagha | diagnosis.started | |
| 05:36:30.798 | bagha | proposal.stored | proposed, RB-006, hash `27d530ac…` |
| 05:36:30.798 | bagha | diagnosis.finished | proposed |
| 05:43:28.939 | jetha | incident.viewed | |
| 05:43:30.408 | jetha | incident.viewed | |
| 05:43:31.353 | jetha | incident.viewed | |
| 05:45:44.415 | jetha | incident.viewed | |
| 05:47:27.716 | jetha | proposal.approved | role approver, head `2ae20704`, hash `27d530ac…` |
| 05:47:29.041 | executor | execution.started | branch `fix/incident-0a74c1c1-…` |
| 05:47:31.326 | jetha | proposal.approval_repeated | a second approval click |
| 05:47:31.336 | executor | execution.skipped | `already_running_or_done` |
| 05:47:32.920 | executor | execution.cloned | head `2ae20704` |
| 05:47:32.954 | executor | execution.diff_applied | `services/orders/app/main.py` |
| 05:47:35.046 | executor | execution.pushed | fix commit `4a42dbbb` |
| 05:47:36.673 | executor | execution.pr_opened | PR 14, CI pending |
| 05:48:08.259 | executor | execution.verified | CI success |
| 05:48:28.946 | jetha | incident.viewed | |
| 05:48:31.394 | jetha | incident.viewed | |

## What this shows

- **The AI proposed; the application executed.** Nothing in the agent can push or open
  a PR. The executor started only after `jetha`'s approval, and re-checked the hash
  itself.
- **Running twice did not open two PRs.** The repeated approval at 05:47:31 was
  recorded and the second execution was skipped.
- **Every step is in the audit log**, with who did it and when.

## What it does not show yet

- The fix PR #14 was not merged and nothing was written to mem0 (both M5).
- The login is a plain API token (GitHub login comes in M4).
- Only one scenario (`missing-env`) and one model run.
