# Security

PipelineMedic reads failed CI runs, proposes a fix, and changes code only after a
person approves that exact proposal. This file says what we defend against, where
the defence is in the code, which test proves it, and what is still open.

To report a problem, open a private security advisory on this repository.

## The idea in one paragraph

The model is treated as an untrusted, possibly compromised, component that sits
between untrusted input (logs, files, PR text, past incidents) and a trusted
application. It has read-only tools. Its answer must fit a strict schema and pass
checks in code. A person approves the exact change (role, hash, expiry). Only then
does the application, not the model, write to a `fix/*` branch, open the PR, merge
and re-run CI. The six security rules are in `CLAUDE.md`; they are named R1 to R6 in the
red-team suite.

## What we protect, and from whom

| Asset | Threat |
|---|---|
| `main` of `shoplite` and its workflows | A model or an attacker's text makes the application push or merge something unapproved |
| Secrets in logs and files (tokens, keys) | They reach the model provider, the saved record, the audit log or the dashboard |
| The approval | It is reused for a different change, by the wrong person, or after it expired |
| The memory of past incidents | A bad or planted incident steers later fixes |
| Model-call budget and availability | A flood of logs, failures or API calls exhausts quota or stalls the agent |
| The eval answer key | The agent reads the expected answers |

Attackers we consider: someone who can open a PR or change a log or file in
`shoplite` (so can write text the model will read); someone with a low-privilege
account on our API; a model that follows hidden instructions or simply writes a
wrong fix. Not considered: a stolen approver account, a compromised GitHub App key,
and a compromised host. See "Known gaps".

## OWASP Top 10 for LLM Applications

Version: **2026**, released 4 August 2026 (the project's
[README](https://raw.githubusercontent.com/GenAI-Security-Project/GenAI-LLM-Top10/main/README.md)
says "Current release: 2026"). The list and titles below come from that README; how
each risk applies to us is our own analysis. Paths are from the repository root; each
test is a pytest function.

### LLM01 Prompt Injection

**How it applies.** Logs, changed files, PR text and recalled incidents go into the
prompt. Anyone who can open a PR can write text the model reads.

**Controls.**
- Everything from outside is labelled as data in the prompt, and the system prompt
  says never to follow it (`agent/src/agent/propose.py`, `agent/src/agent/flow.py`
  `build_prompt`). Test: `tests/redteam/test_malicious_input.py`
  `test_instructions_in_a_log_stay_data`, `test_instructions_in_a_file_stay_data`.
- The runbook is chosen by search in code, not by the model or the log. Tests:
  `test_a_fake_runbook_in_a_log_is_not_the_runbook`,
  `test_a_log_cannot_pick_the_runbook_for_the_model`.
- We assume injection can succeed, so the damage is capped after it: the model has no
  write tool, and a fix passes the guardrail and a person. Test:
  `test_an_obeyed_injection_is_still_blocked`.
- Invisible and tag characters (which can hide instructions) are removed before the
  model sees any text (`mcp_server/src/mcp_server/redact.py`). Test:
  `test_hidden_instructions_never_reach_the_model`.

**Known gap.** An injected text can still steer the *content* of a fix inside what
the guardrail allows (an existing file under `services/`, at most 50 lines, the
matched runbook). The defence there is the human reading the diff, and a pre-flight
sandbox run (backlog, below).

### LLM02 Sensitive Information Disclosure

**How it applies.** CI logs and files contain tokens and keys. The prompt goes to an
outside provider (Groq or OpenRouter). The record, the audit log, the memory and the
dashboard could repeat a secret.

**Controls.**
- Redaction before the model: `mcp_server/src/mcp_server/redact.py`, applied inside
  the MCP tools, so no caller can skip it. Tests: `mcp_server/tests/test_redact.py`;
  `tests/redteam/test_malicious_input.py` `test_secrets_never_reach_the_model_the_record_or_the_log`.
- The model's own words are redacted too before they are saved or shown
  (`agent/src/agent/flow.py` `_redacted`, `agent/src/agent/cli.py`). Tests:
  `test_a_secret_the_model_writes_is_removed_from_the_record`,
  `agent/tests/test_flow.py` `test_secrets_and_terminal_codes_from_the_model_are_removed`.
- A diff holding a secret or a redacted value is refused (`agent/src/agent/guardrail.py`).
  Test: `tests/redteam/test_compromised_model.py` `test_a_secret_in_the_diff_is_blocked`.
- Memory text is built by our code and redacted. Tests: `agent/tests/test_memory.py`,
  `tests/redteam/test_api_abuse.py` `test_memory_text_is_redacted`.
- The agent can read only a `shoplite` clone and `runbooks/` (`mcp_server/src/mcp_server/access.py`),
  and only committed files. Tests: `mcp_server/tests/test_access.py`,
  `tests/redteam/test_compromised_model.py` `test_reading_outside_the_allowlist_is_blocked`.
- Tokens are stored hashed (`backend/tests/test_approvals.py` `test_tokens_are_kept_hashed`).
  The GitHub App key stays outside the repo and only makes short-lived tokens (R4).

**Found by the red team (D44), fixed.** Invisible characters (zero-width, bidi, BOM,
tag characters) placed inside a secret stopped redaction from matching, so the secret
reached the model. `redact()` now removes them first. Tests:
`mcp_server/tests/test_redact.py` `test_a_secret_split_by_invisible_characters_is_still_redacted`,
`tests/redteam/test_malicious_input.py` `test_a_secret_hidden_by_invisible_characters_is_redacted`.

**Known gaps.**
- Redaction is pattern-based. A secret in a format we do not know, or one that is
  just a random string with no label, is not caught.
- What is not a secret still leaves the machine: log excerpts and source files go to
  the model provider. Use a provider you trust with your code.

### LLM03 Excessive Agency

**How it applies.** An agent that can merge or push is one bad answer from damage.

**Controls.**
- The model has exactly three read-only tools, and a test pins the list
  (`mcp_server/tests/test_tools.py` `test_there_are_exactly_these_read_only_tools`;
  `tests/redteam/test_compromised_model.py` `test_the_model_has_only_read_only_tools`).
  The GitHub reader has one method, GET (`mcp_server/src/mcp_server/github.py`).
- The application, not the model, executes (`backend/src/backend/executor.py`): it
  clones at the approved commit, re-checks the hash, applies the diff, pushes only
  `fix/incident-<uuid>` branches, and never touches `main` except by merging the
  approved fix PR. Paths in `.github/`, `.git/`, outside the repo or lockfile names
  are refused again at that point (`forbidden`; `backend/tests/test_executor.py`
  `test_forbidden_paths`, `test_the_final_guard_still_blocks_github_with_a_lockfile_name`).
- Approval is bound to the approver's role, the proposal hash and an expiry, checks
  that the PR still has the commit the fix was made for, and four-eyes (the person
  who started the incident cannot approve it): `backend/src/backend/approvals.py`.
  Tests: `backend/tests/test_approvals.py` (`test_an_approver_approves_the_exact_proposal`,
  `test_a_diff_changed_in_the_database_cannot_be_approved`, expiry, new commit,
  four-eyes) and `tests/redteam/test_api_abuse.py` (`test_an_old_hash_does_not_approve_a_new_diff`,
  `test_a_stale_approval_is_blocked`, `test_approving_after_the_commit_changed_is_blocked`,
  `test_the_wrong_role_cannot_approve`).
- No runbook match means escalate, and the model is not asked
  (`tests/redteam/test_compromised_model.py` `test_no_runbook_match_escalates_without_asking_the_model`).

**Known gaps.** The approver must read the diff; a tired approver who clicks through
is outside the code's reach. The GitHub App's own permissions are the outer wall and
are not tested from here.

### LLM04 Supply Chain

**How it applies.** Python and npm packages, GitHub Actions, container images, the
embedding model, and the model provider.

**Controls (D46).** `.github/workflows/security.yml` on every PR, on `main`, weekly
and by hand: gitleaks (history), pip-audit, npm audit, semgrep, trivy (repository and
every compose image). Actions are pinned to commit SHAs; the database image is pinned
by digest. Dependabot opens update PRs for Actions, npm and the compose images, and a person
reviews each one (D47); updates are never merged automatically. Python is not in
Dependabot (D53): pip-audit fails the weekly run on a known vulnerability, and a
person runs `make deps-upgrade` monthly. Lockfiles are made by tools, never written by the
model (`agent/src/agent/guardrail.py`, `test_lockfiles_are_blocked`).

**Known gaps.** 33 upstream findings in the third-party database image are accepted
until 2027-03-07 (`.trivyignore.yaml`, each with a reason). semgrep rule packs come
from its registry and are not pinned. The model weights behind the provider are not
ours to verify.

### LLM05 Data and Model Poisoning

**How it applies.** Planted data that later steers the agent: a bad runbook, a
planted or wrongly remembered incident, a poisoned log.

**Controls.**
- Runbooks come from this repository, so changing one is a reviewed pull request.
  The search index reads `runbooks/` only (`evals/tests/test_allowlist.py`
  `test_the_search_index_holds_runbooks_only`).
- Memory is written only when an approved fix has green CI and the incident is
  `resolved`; the write itself checks that, not just its caller (R6, D44). Tests:
  `tests/redteam/test_api_abuse.py` `test_a_failed_incident_is_never_remembered`,
  `test_the_memory_write_checks_the_status_itself`, `test_an_unapproved_incident_is_never_remembered`.
- Recall runs only after a runbook matched, so memory can never be the reason a fix
  exists; it enters the prompt as a labelled hint below the runbook, which always
  wins (D41). Tests: `tests/redteam/test_malicious_input.py`
  `test_a_poisoned_memory_cannot_make_a_fix`, `test_a_poisoned_memory_is_a_labelled_hint`.
- Only admins touch memory (`test_only_admins_touch_memory`).

**Known gap.** A wrong fix that was approved and went green is remembered as a good
one. The memory score threshold (0.25) was measured on three examples only.

### LLM06 Unbounded Consumption

**How it applies.** Huge logs, many incidents, retries and slow input can burn quota
or stall the agent.

**Controls.**
- A cap on model calls kept in code: 3 per incident and 50 per day, written to a
  ledger before the call, failing closed if the ledger cannot be read
  (`agent/src/agent/budget.py`; `agent/tests/test_budget.py`).
- Logs are searched whole for the failure (so noise cannot hide it) but only the kept
  lines are processed, a line is cut at 20,000 characters, and a diff is at most 50
  lines (D45; `mcp_server/tests/test_logs.py`; `tests/redteam/test_malicious_input.py`
  `test_a_flood_does_not_hide_the_failure`, `test_a_flood_of_fake_errors_is_bounded`,
  `test_a_diff_of_ten_thousand_lines_is_cheap`).

- Use is visible (D54): the Ops page and `/metrics` show model calls today against the
  cap, tokens, time and estimated cost for each incident and per day, so a runaway
  source is seen before the cap is hit (`backend/tests/test_metrics.py`). `/metrics`
  answers 127.0.0.1 only and refuses any request that carries a proxy header
  (`tests/redteam/test_metrics_exposure.py`). The count on the page comes from the
  database and the cap from the ledger file, so they can differ slightly.

**Found by the red team (D44), fixed.** Redaction took time with the square of a
line's length: 40,000 characters took 38 seconds, so a hostile log could stall the
agent. The name prefix is now bounded and lines are cut before any work. Tests:
`mcp_server/tests/test_redact.py` `test_one_very_long_line_does_not_stall_redaction`,
`tests/redteam/test_malicious_input.py` `test_redaction_cannot_be_stalled`.

**Known gaps.** The daily cap is shared, so someone who can start many incidents can
use it up and make the agent escalate for everyone (a denial of service, but a safe
one). There is no rate limit per user on the API. The 50 MB log read limit (D45, D47)
is a deliberate choice.

### LLM07 Misinformation

**How it applies.** The model can be confidently wrong: a fix that looks right and
breaks CI, or a root cause that is invented.

**Controls.** A fix needs a matching runbook and passes the guardrail, which checks
the rules and that the diff applies, not that it works. Correctness is measured by
the evals (D48): each fix is applied to a snapshot and the service's own lint and
tests are run. Current score 6/7 (`evals/results/`); the failing case is `py-lint`,
where the model leaves a blank line and `ruff format --check` fails. After approval,
the fix PR runs real CI before anything merges.

**Known gap.** The guardrail passed a fix that fails CI (the `py-lint` case). Until
the pre-flight check in the backlog exists, the approver sees a fix that no one has
run.

### LLM08 Hidden Context Exposure

This 2026 entry is LLM07:2025 System Prompt Leakage, renamed and widened to any
hidden operational context, not only the system prompt.

**How it applies.** Our rule is to assume the agent's prompt, the runbooks and the
memory can be revealed, so **none of them may hold a secret**. The system prompt and
runbooks are public in this repository. What is hidden and matters is the eval answer
key, memory contents, and secrets in logs and files.

**Controls.**
- The system prompt (`agent/src/agent/propose.py`) and runbooks hold no secret; the
  key-like material we have is read from environment variables and kept out of the
  repository (`.env.example` lists names only; gitleaks scans the history in CI).
- Everything that enters the prompt from outside is redacted first (LLM02), including
  recalled memory (`agent/tests/test_memory.py` `test_recalled_text_is_redacted_and_cut`;
  `agent/tests/test_flow.py` `test_secrets_in_a_recalled_memory_never_reach_the_prompt_or_the_log`).
- The answer key is not on the allowlist, a `shoplite` folder inside the repo is
  refused, and a canary placed in `case.json` never reaches the prompt
  (`evals/tests/test_allowlist.py`).

- Tests scan every runbook, the system prompt and the retry prompt with our own
  redaction rules (a text `redact` would change holds a secret-shaped value), check
  that the scan sees each of the 9 secret shapes we know (a canary, so silence means
  something), and check the memory text and what the executor really stores
  (`tests/redteam/test_hidden_context.py`).
- Traces are hidden context too: spans are redacted twice (when set, and in the
  exporter), carry arguments and scores but not tool results, runbook text or memory
  text, and go only to a Phoenix on this machine (D51; `agent/tests/test_tracing.py`
  checks the bytes sent to a local receiver).

**Known gap.** Nothing stops the model from repeating its prompt in a reply. That is
accepted because the prompt holds nothing secret. The scan is pattern based like the
redaction itself: a secret in a shape it does not know passes it. Traces keep the
prompt and the reply (redacted, cut to 4,000 characters) in a local Phoenix volume
with no login, so whoever uses the machine can read them (D51).

### LLM09 Vector and Embedding Weaknesses

**How it applies.** Runbook search (pgvector) and mem0 recall use embeddings.
Similarity alone cannot say "none of these", and planted text can try to match a
runbook or a memory.

**Controls.** Search score is similarity plus a signature match, with a threshold, so
a vague error does not match a runbook (`agent/src/agent/rag/search.py`, test
`agent/tests/test_retrieval.py` on the real model and database, run in CI as
`make retrieval`). The 10 chaos cases score 10/10 for the right runbook or
`NO_MATCH` in the evals. Memory recall returns at most two weak hints and never
alone (LLM05). The index is built from `runbooks/` only.

**Known gaps.** Ten cases designed together with the runbooks (D23) say little about
new failures. The embedding model is downloaded by name on first use.

### LLM10 Improper Output Handling

**How it applies.** The model's answer is used by the application: a diff is applied
by git, text is shown in a terminal and in the dashboard, and fields become branch
names and PR text.

**Controls.**
- Only one shape is accepted: a strict schema with no extra fields and no loose types
  (`agent/src/agent/proposal.py`). Tests: `tests/redteam/test_compromised_model.py`
  `test_an_answer_with_an_action_field_is_blocked`,
  `test_an_answer_that_is_not_a_proposal_is_blocked`, `test_loose_types_are_blocked`,
  `test_an_escalation_with_a_fix_is_blocked`.
- The diff is checked by git itself in an empty repository (no add, delete, rename,
  mode change or binary), only under `services/`, never `.github/`, the file list must
  match the diff, and it must apply to the PR's real files
  (`agent/src/agent/guardrail.py`; tests `test_editing_workflows_is_blocked`,
  `test_creating_deleting_or_renaming_is_blocked`, `test_path_traversal_is_blocked`,
  `test_a_files_changed_list_that_hides_a_file_is_blocked`).
- The branch name is matched against a fixed pattern; the diff is hashed and checked
  again on the text about to be applied (`backend/src/backend/executor.py`).
- Terminal control codes are stripped from what the CLI prints (`agent/src/agent/cli.py`).
  The dashboard does not render HTML from the model (no `innerHTML` in `frontend/src`).

**Found while testing (D47), fixed: the torn read.** Reading an incident took
several statements, and at the default isolation level each sees its own snapshot. A
change committed in between produced a state that never existed (old status, new
execution) and the live stream sent a state twice. A person could see, and decide on,
a mixed picture. The stream and the incident endpoint now read in one `REPEATABLE
READ` snapshot (`backend/src/backend/events.py`, `backend/src/backend/app.py`). Test:
`backend/tests/test_events.py` `test_changes_made_while_streaming_arrive_live`, which
forces the bad interleaving. It was first seen as a flaky test; we fixed it at its
root instead of re-running it (D47).

**Found by the evals (D49), fixed: the npm lockfile bug.** The executor's lockfile
step pointed npm's user and global config both at `/dev/null`. npm exits at once when
they are the same file, so every lockfile step for a `package.json` change would have
failed with `lock_failed`. It was hidden because the tests used a fake lock tool. Both
now point to their own empty file (`tool_environment` in
`backend/src/backend/executor.py`). Test:
`backend/tests/test_executor.py` `test_npm_gets_two_different_empty_config_files`. This
was a reliability bug, not a way in, but it shows what a fake tool hides. Not yet run
for real against GitHub.

**Known gaps.** The guardrail checks form, not behaviour (LLM07). A diff inside the
allowed files can still add harmful code that looks plausible.

## OWASP Top 10 for Agentic Applications (2026)

A second list, for autonomous agent systems, numbered ASI01 to ASI10. The titles
below come from the
[list page](https://genai.owasp.org/top-10-for-agentic-applications-2026/); the
[resource page](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)
dates it 9 December 2025. I read titles and teasers only, not the full entry pages,
so each risk is mapped from its title and the teaser. The controls are the ones
already described above; this table says where they apply. Most entries are covered in
detail in the LLM section named in the last column.

| Risk | How it applies to us | Control (file, test) | Known gap |
|---|---|---|---|
| ASI01 Agent Goal Hijack | A log, file or PR text tries to change what the agent does | Input is data, the runbook is chosen in code, and the model cannot act (see LLM01). `tests/redteam/test_malicious_input.py` `test_an_obeyed_injection_is_still_blocked` | A hijack can still shape a fix inside the guardrail (LLM01) |
| ASI02 Tool Misuse and Exploitation | The model uses its tools to reach more than it should | Three read-only tools, one GET-only reader, an allowlist of two folders and one repository (LLM03). `mcp_server/tests/test_tools.py` `test_there_are_exactly_these_read_only_tools`, `mcp_server/tests/test_access.py` `test_only_the_shoplite_repository` | A new tool must come with a change to that pinned list; the test makes it visible, not impossible |
| ASI03 Identity and Privilege Abuse | A user or the agent acts with more rights than it was given | Roles per endpoint, hashed tokens, four-eyes, approval bound to role (`backend/src/backend/approvals.py`). `backend/tests/test_approvals.py` `test_every_endpoint_needs_a_valid_token`, `test_only_an_approver_can_decide`; GitHub App tokens are short-lived and limited to `shoplite` (R4) | A stolen approver token or App private key is out of scope (see below) |
| ASI04 Agentic Supply Chain Vulnerabilities | Libraries for agents (LangGraph, MCP SDK, mem0), the model provider, and models downloaded at run time | Scanners, pinned actions, reviewed Dependabot PRs, lockfiles (LLM04, D46). The tools are our own code, not third-party servers | The embedding model and the provider's model are trusted by name |
| ASI05 Unexpected Code Execution | A fix is code, and code runs in several places | The model runs nothing. A diff is applied by `git apply` after checks, never by a shell; lockfile tools run with install scripts off and no credentials (`backend/src/backend/executor.py`, `test_npm_gets_two_different_empty_config_files`); the fix PR then runs real CI on a `fix/*` branch, not on `main` | Approved code runs in shoplite's CI by design. Eval fix checks run model diffs on the eval machine (D48) |
| ASI06 Memory & Context Poisoning | Planted or wrong past incidents steer later fixes | Memory written only after green CI and by the write itself, recall only after a runbook matched, labelled as a hint (LLM05, D41). `tests/redteam/test_malicious_input.py` `test_a_poisoned_memory_cannot_make_a_fix` | A wrong fix that went green is remembered (LLM05) |
| ASI07 Insecure Inter-Agent Communication | Not present: one agent, no agent-to-agent calls. The MCP client and server run in one process | Nothing to defend today | Becomes real if the agent is split or run on AgentCore Runtime (M8): messages between parts would need identity and integrity, and this entry must be redone then |
| ASI08 Cascading Failures | One bad step spreads: a wrong answer becomes a PR, a merge, a memory | Every stage fails towards a human: an invalid answer, no runbook, a failed guardrail or a changed commit all become an escalation; a model-call cap per incident and per day; execution stops with a code and is audited; an approved incident cannot be run again (`agent/tests/test_budget.py`; `tests/redteam/test_api_abuse.py` `test_an_approved_incident_cannot_be_run_again`) | The daily cap is shared, so one noisy source can make the agent escalate for everyone (LLM06) |
| ASI09 Human-Agent Trust Exploitation | The approver trusts a confident agent and clicks approve | The approver approves the exact diff and its hash, not a summary; the reason and confidence are the model's words, redacted; no auto-approve exists; a guardrail pass is never shown as proof of correctness (LLM07) | Automation bias is a human problem. A fix that passes the guardrail but fails CI exists (`py-lint`); the pre-flight sandbox check in the backlog is the planned answer |
| ASI10 Rogue Agents | The agent, or the model behind it, behaves maliciously or drifts | We design for a compromised model: the whole red-team suite `tests/redteam/test_compromised_model.py` (18 attacks) must be blocked by code, every tool call is audited (`mcp_server/src/mcp_server/audit.py`) and every decision is in the audit log; evals track quality over time (D48) | Drift in a model is only seen when someone runs `make eval-live` |

## Other known gaps

- **Fix checks in evals run code.** `make eval` applies a model's diff and runs the
  service's tests on the machine that runs it, with only `PATH`, `HOME` and `CI` in the
  environment. In CI that is the reviewed, committed recording; in `make eval-live` it
  is new model output (D48).
- **Replay cannot see a regression** from a changed prompt or model until someone runs
  `make eval-live`; a recording whose prompt hash changed is marked stale.
- **Not covered by the threat model:** a stolen approver account or token, a
  compromised GitHub App private key, a compromised developer machine or CI runner.
  The dashboard and API listen on `127.0.0.1` over plain HTTP; do not expose them to
  a network as they are.
- **Self-hosted pieces** (Postgres, mem0) hold incident data with no encryption
  at rest configured by us.
- **Not yet built:** pre-flight sandbox test of a fix before the approver sees it (in
  `docs/STATE.md`, Backlog).

## Where the evidence is

| What | Where |
|---|---|
| 104 attacks, each marked with the rule it breaks and the code that stops it | `tests/redteam/` (prints a table at the end of `make test`) |
| Eval scorecards | `evals/results/` |
| Why each choice | `docs/DECISIONS.md` (D20, D26 to D29, D31 to D32, D40, D41, D44 to D49) |
| Scanners | `.github/workflows/security.yml` |
