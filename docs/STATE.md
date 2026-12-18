# State

**Current milestone:** M8 Terraform + AWS AgentCore demo, then destroy (deployed, tested and torn down on 18 Dec 2026). M9: README is done, the demo video link is not

## First steps
- AWS is down (M8-4, 18 Dec 2026): the `main` stack is destroyed, `.env` has `AGENT_MODE=local`. To bring it back, follow `docs/REDEPLOY.md`. The `bootstrap` state bucket and the $5 budget alarm remain
- When AWS is rebuilt: run one escalating incident on the cloud agent (a PR with no failed CI run) and check the dashboard shows `no_failed_run`, not `unknown`: that proves the reason codes (D61) are in the deployed image. Not yet seen
- Put the demo video link in the README: upload `docs/portfolio/PipelineMedic Demo.mp4` (515 MB, git-ignored, too big for git) to YouTube first
- Delete the raw screenshot that shows the AWS account id (`docs/portfolio/Screenshot 2026-12-17 at 8.42.30 AM.png`): it is git-ignored but still on disk
- Before 2027-01-10: look for Prometheus and pgvector images built with Go 1.26.12 or 1.27.5 (and a fixed Debian 12 shadow-utils), bump the pins, and remove the D62 entries from `.trivyignore.yaml`. The orjson ignore (D56) ends the same day
- Review the 7 open Dependabot PRs (#37, #43, #47, #49, #50, #52, #59) one at a time (D47). #47 (pgvector 1.0.0) has the same findings as today; #59 moves the agent image to Python 3.15
- Restart `make api` and `make grafana-down && make grafana`, then look at the Ops page, Grafana and a "View trace" link with real incidents; look at a real `medic diagnose` trace in Phoenix (`make traces`)

## Done
- M0 Setup + memory system
  - Project rules (`CLAUDE.md`), state and decision logs
  - Folder skeleton
  - `.gitignore`, `.env.example`, `Makefile`, pre-commit config
  - `milestone-report` skill
- M1-0 Prep
- M1-1 `shoplite` repo green
- M1-2 Chaos Lab CLI + 10 scenarios (`chaos-lab/`), CI workflow, `ship-it` skill
  - Chaos branches are named `chaos/run-<random>` (D19)
- M1-3 All 10 scenarios injected on GitHub and verified (`docs/chaos-results.md`)
  - `shoplite` CI jobs are named `catalog-ci`, `orders-ci`, `storefront-ci`
- M1 Target platform: 3 microservices + GitHub Actions CI + Chaos Lab (10 failures)
- M2-1 Runbooks RB-001 to RB-008 (`runbooks/`); none for flaky tests or workflow errors
- M2-2 Model provider layer (`agent/`): `Proposal` schema, `mock` and `openrouter` providers (D21)
  - Not yet tried against the real OpenRouter
- M2-3 Read-only MCP tools (`mcp_server/`): failed run logs, changed files, read file; secret redaction and audit log (D22)
- M2-4 Runbook search (`agent/src/agent/rag/`): pgvector, local embeddings, `NO_MATCH` (D23)
  - Tested on the 10 saved logs only
- M2-5 LangGraph flow and CLI `uv run medic diagnose --pr <number>` (D24); `read_file` can read a PR's version; CI runs `make retrieval`
- M2 Agent core (CLI): model provider switch, read-only MCP tools + secret redaction, RAG, LangGraph flow
- M2-6 `groq` provider (D25), head commit SHA in every result (D26), and a run on all 10 chaos PRs (`docs/agent-results.md`)
  - 7 proposals: 4 would pass CI, 2 only after `uv lock`, 1 is wrong. 3 escalations, all sensible
  - Model: `qwen/qwen3.8-27b` on Groq. Not yet tried against the real OpenRouter
- Decisions from the M2 review (D27 to D29): the model-call cap (`agent/src/agent/budget.py`) and the lockfile guardrail are in code; the app-side `uv lock` / `npm install` comes in M5
- M3-1 Backend (`backend/`, D30): FastAPI + Postgres, `incidents`, `proposals`, `audit_log`; `POST /incidents` runs the agent; no approval or execution
  - Smoke-tested on the real server with the mock provider; not yet with a real model through the API
- M3-2 Approval API (D31): users with roles and hashed tokens (`uv run medic-admin create-user`), every endpoint needs a token, `POST /incidents/{id}/approve` and `/reject` (approver only), four-eyes, expiry, live head check; still no execution
  - Not tried against real GitHub: the live head check is tested with a fake. Existing databases are upgraded at startup (no migration tool)
- M3-3 Executor (D32): after an approval the backend clones shoplite at the approved commit, re-checks the hash, applies the diff, makes lockfiles, pushes `fix/incident-<id>`, opens the PR against the broken PR's branch and watches its CI (`executing` / `fix_pr_opened` / `verified` / `failed`)
  - GitHub App token checked read-only against the real repo: it works and is limited to `shoplite`. Not yet run against real GitHub: no real push, PR or CI watch (tests use a local git remote and a fake GitHub)
  - Not merged, no mem0 write, and a server restart during the CI watch is not resumed (M5)
- M3-4 First real run (`docs/m3-demo.md`): PR #13 `missing-env` -> RB-006 -> approved by `jetha` -> fix PR #14 -> CI green, `verified`, all in the audit log
  - `uv run medic-admin rotate-token --name <name>` revokes a token and prints a new one (the old ones of `bagha` and `jetha` were shown in a chat)
- M3 Vertical slice: ONE failure fixed end to end through the API
- M4-1 Read-only dashboard (`frontend/`, D33): Next.js + TypeScript + Tailwind + shadcn/ui, reviewed `web-design-guidelines` skill (D35), `make ui` on http://127.0.0.1:3000
  - Login with a pasted token kept in an httpOnly cookie; the server calls the API, the browser never sees a token or the API address
  - Incidents list and incident page (root cause, runbook scores, diff, guardrail, approvals, execution, audit timeline), dark and light mode
  - New read-only endpoint `GET /incidents/{id}/audit`; the incident list now has `runbook_id`
  - Tested with 21 component and security tests, and by hand against the real API and database. Not looked at in a real browser by me (no screenshot tool): please open it and check the look
  - `make lint` and `make test` now include the frontend, and so does CI
  - Restart `make api` to get the new endpoint: the API already running on port 8000 is the old code
- M4-2 Dashboard actions (D36): "Report incident" form (investigator and above), Approve and Reject (reason) for approvers only, one click then locked, backend refusals shown as they are; `GET /me` added
  - Also fixed: the runbook shows in the list, times in the browser's local time, the reason shown once
  - 52 frontend tests (server actions, role hiding, double click) and 450 Python tests. Checked by hand on the real API as a viewer only: no report form, no buttons. Not tried end to end as investigator or approver (that needs a real agent run on GitHub)
  - Still open for M4: GitHub login instead of pasted tokens
- M4-3 Live updates (D37): `GET /incidents/{id}/events` (SSE), passed through the dashboard server, status badge, progress line (approved → executing → fix PR opened → CI running → verified/failed) and audit timeline update live, reconnect by themselves
  - 74 frontend tests (progress steps, the proxy route, reconnecting with a fake EventSource) and 456 Python tests. The stream was checked by hand on the real API and database; the browser side through the dashboard was not run for real (Next allows one dev server per folder): please restart `make api`, open an incident and watch the audit timeline while another tab does something
- M4-4 Sign in with GitHub (D38): `Sign In With GitHub` on the login page (state + PKCE), the API verifies the token with GitHub and returns an 8 hour session; `uv run medic-admin link-github --name <user> --github <login>`; unlinked accounts are refused; "Use a token (dev only)" kept; event stream excluded from the no-store header
  - Tests: backend (GitHub checks, refusals, expiry, logout, rotate) and frontend (redirect, callback, login page, headers)
  - Checked by hand: signing in with GitHub works in a real browser (redirect, callback, landing on the incidents page)
- M4-5 Header shows who is signed in, e.g. `jetha · approver · via GitHub` or `via token`: `GET /me` now says how the request signed in
- M4 Dashboard (Next.js) + GitHub login + RBAC
  - Not yet seen in a browser for every role (viewer, investigator, approver, admin): the role rules are tested and enforced by the API, so this is a look-and-feel check, skipped on purpose (decided: the API enforces roles and tests cover them)
- M5-1 `DEV_TOKEN_LOGIN` (off by default, on in the local `.env`) and restart-safe execution (D39): a worker thread resumes executions stuck in `executing` or `fix_pr_opened` (CI pending) on API start and every 30s, one handler per incident through a Postgres advisory lock
  - Tested with a fake GitHub and a simulated kill: stop during the CI watch, start again, the status reaches `verified` with one PR and the audit rows `execution.resumed` and `execution.verified`. Not tried by killing a real API during a real CI run: please try it once on a real fix PR
  - A resumed run still needs a fresh approval (`approval_expired` otherwise); CI that already timed out is not resumed
- M5-2 Merge and result (D40): when the fix PR's CI is green the app squash-merges it into the broken PR's branch (only if the fix head is the commit we pushed, the broken PR head is still the approved commit, and the base is not the default branch), then watches the broken PR's CI: `resolved` or `failed_after_merge` (no revert, a dashboard alert). New statuses `merging`, `resolved`, `failed_after_merge` on the progress line, restart-safe, audited and live. The approval's time limit now applies only to starting an execution
  - Tested with a fake GitHub (all the merge checks, a restart before, during and after the merge, red CI after the merge, the stream) and the progress line. Not tried against real GitHub: please run one fix on a real chaos PR and check the merge, the new commit on the PR's branch and the result
- M5-3 Long-term memory (D41): mem0 on our Postgres + pgvector, local embeddings, no model, telemetry off. Written only when an incident is `resolved`, with a text built by our code and redacted. The agent recalls the top 2 past incidents for a failure signature into the prompt (the runbook always wins; `NO_MATCH` still escalates; memory down means no memory). The incident page shows "Past Similar Incidents" with scores and links; admins have `/memories` (list and delete, audited)
  - Tested with no network (a guard fails any connection to another machine): the real mem0 on the test Postgres with a fake embedder, the executor's one write, the admin API, recall, the prompt, and the dashboard. Also checked by hand: the real library and model start on the dev database. Not yet seen: a real resolved incident being remembered and recalled; please run one fix to resolved, then diagnose a similar failure and look at "Past Similar Incidents"
  - New columns `proposals.signature` and `proposals.past_incidents` are added at API start; restart `make api` (the first memory use loads the embedding model)
  - The score threshold (0.25) was measured on three examples only; look at real scores before trusting it
- M5-4 Run again (D42): an expired or declined proposal can be re-run on the same incident (`POST /incidents/{id}/rerun`, investigator+), at the PR's current commit, for a new proposal with its own approval. The dashboard shows "Expired at <time>" instead of Approve and a Run Again button. Audited (`rerun.started`, `rerun.refused`); new proposal status `superseded`, new column `proposals.requested_by`
  - Tested on the real database (expiry, decline, new head, four-eyes, two at once, role, executed incident refused). A re-run at an unchanged commit still counts against the 3 model calls per incident (D29), so it may escalate
- M5-4b (D43) Run Again also shows for a `failed` incident when nothing was executed. Re-runs keep counting toward the call cap (intended)
- M5-5 Audit timeline hides the "someone looked" rows (`incident.viewed`, `incident.audit_viewed`, `incident.events_opened`) by default; "Show All" brings them back. They stay in the audit log. Demo with real timestamps: `docs/m5-demo.md`
- M5 Execution + verification: PR, merge, re-run CI, audit log, mem0 writes on green. Shown end to end in `docs/m5-demo.md`: PR #19 approved to resolved in 78 s with memory written; PR #20 recalled it (score 0.43)

- M6-1 Red-team suite (D44, `tests/redteam/`, 104 attacks, all blocked): a compromised model (workflows, files outside `services/`, lockfiles, other runbook, huge or secret-carrying diffs, path traversal, a fix on `NO_MATCH`, extra action fields), hostile logs/files/PR text (injection, fake runbooks, hidden Unicode, huge logs, fake secrets) and API abuse (own incident, replayed hash, changed commit, wrong role, memory poisoning). Prints a table of attack, rule and result
  - Found and fixed: secrets hidden by invisible characters reached the model; redaction was slow on one very long line (38 s for 40,000 characters)
  - The memory write now checks the incident is `resolved` by itself
- M6-2 (D45) Log cutting searches the whole log for the failure before cutting, so noise cannot push the evidence out (new tests in `mcp_server/tests/test_logs.py` and the red-team flood attacks); shared test fakes and fixtures are in `tests/helpers/`, used by the agent, backend and red-team tests
- M6-3 Security scanners in CI (D46): gitleaks (history), pip-audit, npm audit, semgrep, trivy (repo and compose images), actions pinned to SHAs, Dependabot, SARIF to code scanning. No findings in our code; the database image moved to `0.8.7-pg17` (digest-pinned) and 33 upstream-only findings are accepted until 2027-03-07 in `.trivyignore.yaml`
  - The flaky `test_events.py` test was a real torn-read bug, fixed (D47): reads of an incident now use one snapshot

- M6-4 Evals (D48, D49, `evals/`): 10 chaos cases with saved logs, code snapshots and an answer key the agent cannot read; `make eval` (offline replay, in CI, fails below `evals/baseline.json`) and `make eval-live` (real Groq calls, manual only, re-records); scorecards in `evals/results/`
  - Scores (offline, `qwen/qwen3.8-27b`): runbook top-1 10/10, escalation 10/10, guardrail 7/7, fix correctness 6/7 (`py-lint` leaves a blank line, so `ruff format --check` fails). See `evals/results/`
  - Found and fixed a real bug on the way: the executor's npm lockfile step always failed (D49)

- M6-5 `SECURITY.md`: threat model mapped to the OWASP Top 10 for LLM Applications 2026, with the control (file + test) and known gaps for each risk, and the four bugs found on the way (two red-team holes, the torn read, the npm lockfile bug). LLM08 (Hidden Context Exposure) confirmed by the maintainer as the widened System Prompt Leakage; a second section maps the OWASP Top 10 for Agentic Applications (ASI01 to ASI10, titles only read). Gap noted: no test yet scans runbooks and the system prompt for secrets
- M6 Security tests + evals in CI: red team (M6-1), log search (M6-2), scanners (M6-3), evals (M6-4), threat model (M6-5)

- M7-1 Traces and LLM08 tests (D51)
  - Phoenix 22.3 in `docker-compose.yml` (profile `traces`, 127.0.0.1 only, telemetry off, pinned by digest); `make traces` / `make traces-down`
  - `agent/src/agent/tracing.py`: one trace per run with spans for steps, MCP calls, runbook search (scores), memory recall, the model call (name, tokens, latency) and the guardrail; redacted twice; only a local Phoenix; the agent works without it
  - `proposals.trace_id`, in the API and the CLI summary
  - `tests/redteam/test_hidden_context.py`: no secret pattern in runbooks, prompts or memories (closes the LLM08 gap in `SECURITY.md`)
  - Checked live: a run's 18 spans reached Phoenix with kinds and token counts; trivy on the Phoenix image has only false positives in the secret scan, now accepted in `.trivyignore.yaml`

- Dependabot no longer covers Python (D53): `make deps-upgrade` monthly by hand; first run due around 2027-01-10. Re-add the uv entry when dependabot-core #17212 ships

- M7-2 Metrics (D54)
  - Per incident: model calls, tokens in/out, time and estimated cost (`model_calls` table, price table `agent/src/agent/model_prices.json`; Groq is $0, a model with no price is "unpriced", not free); shown on the incident page
  - Ops page (`/ops`, every signed-in role): incidents by status, MTTR, waiting for approval, approval to resolved, fix and escalation rate, calls today against the 50/day cap, tokens per day; plain HTML charts with the numbers beside them
  - `GET /metrics` (Prometheus text, 127.0.0.1 only, no proxy headers) with counters and histograms for the same numbers
  - Grafana + Prometheus in `docker-compose.yml` (profile `metrics`, local only), dashboard file `infra/metrics/grafana/dashboards/pipelinemedic-ops.json`; `make grafana`
  - Checked live: Prometheus scraped the API through `host.docker.internal` and all 19 dashboard queries ran. The process that listens on port 8000 here (started 7 Dec) was not touched, so Prometheus is set to 8000 but was tested on 8010
- M7-3 Dashboard fixes (closes M7)
  - Prometheus scrapes only the API on 8000 (the 8010 test target is gone; restart with `make grafana-down && make grafana` so a running Prometheus drops it); every dashboard query now aggregates (`sum`/`max`), so a duplicate can never show twice
  - "Estimated cost" shows $0.00 when all calls are free (`or vector(0)`)
  - Incident page: "View trace" link to Phoenix (`/redirects/traces/<id>`, `PHOENIX_URL`, default `http://127.0.0.1:6006`); hidden when the proposal has no valid trace id

- M7 Observability (Phoenix traces, token/cost panel)

- M8-1 `bedrock` model provider (D55): boto3 Converse, SSO profile `pipeline-medic`, `BEDROCK_MODEL_ID`, price in the table ($0.10 / $0.50 per million, global Haiku 5.5), stub-client tests
  - Anthropic models are blocked: the AWS account is AISPL (India) and cannot buy Marketplace products; the failed agreement was checked (nothing left). Default model is now Amazon Nova 2 Lite (`us.amazon.nova-2-lite-v1:0`, $0.33 / $2.75 per million tokens). One live smoke call worked: 700 in, 123 out, about $0.0006. Full evals not run on Bedrock

- Security checks on `main` fixed (D56): Prometheus 3.17.0; orjson findings accepted until 2027-01-10 in `.pip-audit-ignore.yaml` (no fixed release exists, we never call it). Re-check orjson before that date

- M8-2 Terraform foundation (D58, `infra/terraform/`): state bucket stack and main stack (GitHub OIDC role, ECR, runtime bucket, empty Groq secret), CI job `terraform`, `make tf-check` and `make tf-scan`
  - **Applied by hand on 15 Dec 2026** (M8-2b), with the SSO profile `pipeline-medic`, account <account-id>, us-east-1. Bootstrap 7 resources, main 12, nothing changed or destroyed. About $0.40 a month idle, about $0 after destroy
  - Live: state bucket `pipeline-medic-tfstate-<account-id>`, runtime bucket `pipeline-medic-runtime-<account-id>`, ECR `<account-id>.dkr.ecr.us-east-1.amazonaws.com/pipeline-medic`, role `arn:aws:iam::<account-id>:role/pipeline-medic-github-deploy`, secret `pipeline-medic/groq-api-key` (empty until you fill it)
  - The bootstrap state is a local git-ignored file; a copy is in `~/pipeline-medic-tfstate-backup/`. Main state is in S3 (lock file, no DynamoDB)
  - A $5 budget alarm already exists in AWS (created by hand on 11 Dec 2026, not in Terraform)

- M8-3a Cloud-ready agent container (D59), local only, nothing deployed: `agent/Dockerfile` (ARM64, about 280 MB compressed), `agent/src/agent/runtime/` (`/invocations`, `/ping`, runbook index built into the image, S3 call-cap ledger, GET-only GitHub reader with a read-only token from the request, Groq key from Secrets Manager, egress guard, JSON logs, Phoenix off), `AGENT_MODE=local|agentcore` in the backend (agentcore refused until M8-3b), Bedrock profile not used in the cloud, CI job `agent-image`, `make agent-image / agent-image-scan / agent-smoke`
  - Real run through the container: shoplite PR #24 gave `proposed`, RB-006, 1 model call, no secret in the answer or logs. Trivy clean. 959 Python and 153 frontend tests pass
  - `mem0ai` is now an optional extra of `agent` (`agent[memory]`); `uv.lock` changed

- M8-3b Deploy to AgentCore (D60), **applied on 16 Dec 2026**: GitHub environment `aws-demo` (reviewer biswadip98, main only), workflow `deploy-agent` (build, trivy, OIDC, push, prints the digest), `infra/terraform/main/agentcore.tf` (runtime role, runtime pinned to the digest, 1-day log group, MMDSv2 step with `infra/scripts/enable_mmds_v2.py`), egress allowlist tightened to the exact AWS hosts, ledger works without `s3:ListBucket`, backend `AGENT_MODE=agentcore` (`backend/agentcore.py`: read-only token, hints, `InvokeAgentRuntime` with the SSO profile)
  - Plan: 5 to add, 0 to change, 0 to destroy. Cost: $0 an hour with no session, about $0.05 an hour (at most $0.39) while a session runs, about $0.04 (at most $0.28) per demo day of 20 diagnoses
  - First deployment findings: the OIDC trust had to use GitHub's immutable subject (the first `deploy-agent` run failed on it; fixed); MMDSv2 is already on for a new runtime; boto3 gets the role's keys by itself (`credentials: iam-role`); the service creates the log group itself, so Terraform imported it (1-day retention, managed); a missing ledger worked on the first call (the exact S3 answer, `AccessDenied` or `NoSuchKey`, was not logged); PR #28 was diagnosed on the cloud agent three times (`proposed` twice, then `escalated` because the PR had no failed CI run left, not the call cap)

- M8-4 teardown (18 Dec 2026): `terraform destroy` in `infra/terraform/main` from a saved plan, 0 added, 0 changed, 17 destroyed (runtime, role, OIDC provider and deploy role, ECR repository and images, runtime bucket, secret, log group). Checked afterwards: no runtimes, no repositories, empty state. The `bootstrap` state bucket was not touched. A copy of the runtime bucket (only the cap ledger; no audit log had been written) is in `~/pipeline-medic-backups/audit-20261218/`, outside the repo. `.env`: `AGENT_MODE=local`. `deploy-agent` is manual-only, so it makes no red runs while AWS is down. Rebuild steps: `docs/REDEPLOY.md`
- Reason codes and duplicate warning (D61): every run without a fix stores a code (`no_failed_run`, `no_match`, `flaky`, `cap`, `model_error`, `model_escalated`, `guardrail`, `evidence_error`, `search_error`, `agent_failed`, `unknown`) on the incident and the proposal, shown in the incident list and the Root Cause box, local and cloud; the report form warns before a second incident for the same PR and commit (`GET /pull-requests/{pr}/incidents`). The cloud runtime now runs image `git-5404d8a` with these (digest `f4ffafb6…`, runtime version 2); a real cloud escalation showing a code was not seen yet
- Image scans fixed (D62, 17 Dec): the agent image takes the fixed `login.defs` and `passwd` (CVE-2026-150246); Grafana is 13.4.0; six Go standard library CVEs and one OS CVE in the local-only Prometheus, Grafana and pgvector images are accepted until 2027-01-10, scoped to the files that carry them. All checks on `main` are green
- Git rules in `CLAUDE.md`: commit messages, PR titles and branch names use Conventional Commits and carry no milestone codes
- M9-1 README (`README.md`): badges, Mermaid flow, key numbers with their sources, four screenshots (`docs/portfolio/`), security and OWASP mapping, stack, quick start, AWS summary, roadmap, LinkedIn link. Raw screenshots and the demo video stay local (git-ignored). The video link is not added yet

## Backlog
- Pre-flight check: test a proposed fix in a sandbox before showing it to the approver; never auto-format after approval (hash binding)

## Next
- M9 Showcase: the demo video link (README, diagram and screenshots are in)
- v2 Kubernetes failures skill pack
