# M5 demo: approve, merge, resolve, remember, recall

Two real incidents on the `shoplite` repo, both the same failure: `ORDER_CURRENCY`
is not set in CI (runbook RB-006, service `orders`). Times come from the audit log
(stored in UTC). Local time is IST, which is UTC+5:30.

## PR #19: approved, fixed, merged, remembered

Incident `4d34cf85`. The AI proposed; the application did everything after the approval.

| IST | UTC | Who | Audit action | What it shows |
|---|---|---|---|---|
| 08:43:33 | 03:13:33 | bagha | `proposal.stored` | Run again (D42): a new proposal for RB-006, same diff hash `27d530ac…` |
| **08:45:32** | 03:15:32 | jetha (approver) | `proposal.approved` | The approval is for this exact hash and the PR's head `0c3d9909` |
| 08:45:33 | 03:15:33 | executor | `execution.started` | The application takes over, on branch `fix/incident-4d34cf85-…` |
| 08:45:38 | 03:15:38 | executor | `execution.cloned`, `execution.diff_applied` | Only `services/orders/app/main.py` changes |
| 08:45:40 | 03:15:40 | executor | `execution.pushed` | Pushed to the `fix/*` branch, never to `main` |
| 08:45:42 | 03:15:42 | executor | `execution.pr_opened` | Fix PR #21, CI pending |
| 08:46:13 | 03:16:13 | executor | `execution.verified` | The fix PR's CI is green |
| 08:46:13 | 03:16:13 | executor | `execution.merging` | Merge starts (the app merges, not the model) |
| 08:46:18 | 03:16:18 | executor | `execution.merged` | Merged; PR #19's CI starts again |
| **08:46:50** | 03:16:50 | executor | `execution.resolved` | PR #19's CI is green on its new head |
| 08:46:50 | 03:16:50 | executor | `memory.written` | Memory `d2b753d3…` written, only now that CI is green |

From approval to resolved: **78 seconds**.

How it got there (also in the log): the first proposal was made on 6 Dec at 20:18 UTC.
Nobody approved it in time, and six approval attempts were refused with `expired`
(the window is 30 minutes). On 7 Dec at 03:13 UTC the incident was run again
(`rerun.started`, `after: expired`, which marked the old proposal `superseded`),
and that new proposal is the one that was approved.

## PR #20: the same failure, recalled from memory

Incident `37541f2c`, started 08:51:39 IST (03:21:39 UTC).

| IST | UTC | Who | Audit action | What it shows |
|---|---|---|---|---|
| 08:51:39 | 03:21:39 | bagha | `incident.created`, `diagnosis.started` | A new failure on PR #20 |
| 08:52:06 | 03:22:06 | bagha | `proposal.stored`, `diagnosis.finished` | RB-006 again, the same diff hash |

While diagnosing, the agent recalled the PR #19 incident (memory `d2b753d3…`,
`orders`, RB-006) with **score 0.43** (stored as 0.428). It is shown on the incident
page under "Past Similar Incidents".

Memory is a hint, not an authority: the runbook still decided the fix, and the
proposal still waits for an approver. PR #20 was left at `proposed` on purpose; this
demo is about recall, not a second merge.

## What to look at

- Incident page for PR #19: the progress line, the Approvals box and the Audit Timeline (the timeline hides "someone looked" rows by default; use Show All to see them).
- Incident page for PR #20: "Past Similar Incidents".
- Admin, `/memories`: the one stored memory, with its delete button.
