# Agent results

`uv run medic diagnose --pr <n>` on the 10 closed Chaos Lab PRs of `shoplite`.

- **Run:** 2026-12-06, provider `groq`, model `qwen/qwen3.8-27b`, one run per PR.
- **Commit:** each result is bound to the PR's head commit (first 8 characters
  below; the full SHA is in `logs/proposals/<pr>-<time>.json`).
- **"Fix correct?"** was checked by hand: each saved diff was applied to a scratch
  clone of `shoplite` at that commit, then the service's own CI checks were run
  (`uv sync --locked`, `ruff check`, `ruff format --check`, `pytest`; `npm ci`,
  `npm run lint`, `npm test`; `docker build`).

## Results

| PR | Scenario | Expected | Result | Runbook | Guardrail | Fix correct? |
|---|---|---|---|---|---|---|
| [#9](https://github.com/biswadip98/shoplite/pull/9) `22bb0332` | `py-missing-dep` | RB-001, fix | proposed | RB-001 | passed | **Partly.** Right package, but `uv.lock` was not updated, so `uv sync --locked` fails. Works after `uv lock` |
| [#10](https://github.com/biswadip98/shoplite/pull/10) `a686f933` | `py-test-failure` | RB-002, fix | proposed | RB-002 | passed | **Yes.** `ge=0` back to `ge=1`; lint, format and 5 tests pass. The test was left alone |
| [#8](https://github.com/biswadip98/shoplite/pull/8) `dddd23e7` | `py-lint` | RB-003, fix | proposed | RB-003 | passed | **No.** `import os` is gone but a blank first line is left, so `ruff format --check` fails |
| [#7](https://github.com/biswadip98/shoplite/pull/7) `26395d3c` | `py-dep-conflict` | RB-004, fix | proposed | RB-004 | passed | **Partly.** Starlette pin relaxed to fastapi's range, but `uv.lock` was not updated. Works after `uv lock` |
| [#3](https://github.com/biswadip98/shoplite/pull/3) `789e5810` | `docker-bad-base` | RB-005, fix | proposed | RB-005 | passed | **Yes.** `slmi` to `slim`; `docker build` succeeds |
| [#5](https://github.com/biswadip98/shoplite/pull/5) `35f0be57` | `missing-env` | RB-006, fix | proposed | RB-006 | passed | **Yes.** `os.getenv("ORDER_CURRENCY", "USD")`, as RB-006 allows for a harmless setting; all checks pass |
| [#6](https://github.com/biswadip98/shoplite/pull/6) `2dafb399` | `npm-lock-drift` | RB-007, fix | escalated | RB-007 | not reached | **No fix.** The model said regenerating `package-lock.json` cannot be done in a small diff. It is right that it cannot: a human must run `npm install` |
| [#11](https://github.com/biswadip98/shoplite/pull/11) `6b9340bc` | `ts-compile` | RB-008, fix | proposed | RB-008 | passed | **Yes.** `Number(process.env.PORT ?? 3000)`; lint, type-check and 2 tests pass |
| [#4](https://github.com/biswadip98/shoplite/pull/4) `2a50d3a2` | `flaky-test` | escalate | escalated | none | not reached | **Right to escalate.** "possible flaky test, a human may re-run CI"; no model was asked |
| [#12](https://github.com/biswadip98/shoplite/pull/12) `c8a44507` | `workflow-bad-action` | escalate | escalated | none | not reached | **Right to escalate.** `NO_MATCH`; no model was asked |

## Summary

- **Runbook:** the right runbook was found for 8 of 8 failures that have one.
- **Escalation:** 2 of 2 failures without a runbook were escalated before any model
  call. Of the 8 with a runbook, 7 got a proposal and 1 (#6) was escalated by the model.
- **Guardrail:** all 7 proposals passed; none was rejected. The guardrail checks the
  rules (runbook, files, size, applies cleanly), not whether a fix works.
- **Correct fixes:** 4 of 7 would turn CI green as they are (#3, #5, #10, #11).
  2 need the lockfile regenerated (#7, #9). 1 is wrong (#8).
- **Nothing was applied.** The agent changed nothing in `shoplite` or on GitHub.

## What this shows

1. **A guardrail that passes is not a correct fix.** #8 passed every check and
   still fails CI. A human, or a CI run on a `fix/*` branch (M5), must judge it.
2. **Lockfiles are a gap.** RB-001 and RB-004 both say to commit `pyproject.toml`
   and `uv.lock` together, but a diff of at most 50 lines cannot carry a lockfile.
   A possible next rule: reject a change to `pyproject.toml` or `package.json`
   without a lockfile step, or let the application run `uv lock` after approval.
3. **Models are weak at hunk headers.** In the model trial, most replies had
   `@@` lines without numbers, which git refuses. Showing the files with line
   numbers and one exact example in the prompt fixed it for `qwen3.8-27b`.

## How the model was chosen

Three Groq models, each on PRs #8, #9 and #10 (JSON mode on). A fix counts when it
passed the guardrail.

| Model | Valid JSON first try | Fix passed the guardrail, before the prompt change | After |
|---|---|---|---|
| `openai/gpt-oss-20b` | 6 of 6 | 0 of 3 | 1 of 3 |
| `openai/gpt-oss-120b` | 6 of 6 | 0 of 3 | 1 of 3 |
| `qwen/qwen3.8-27b` | 6 of 6 | 1 of 3 | **3 of 3** |

`qwen/qwen3.8-27b` also answered fastest (about 1 s). All three always returned
valid JSON, so JSON mode works; the difference is in writing a diff.

## Limits of these results

- One run per PR. A model can answer differently next time.
- #8, #9 and #10 were used to tune the prompt, so they are the most optimistic rows.
- The 10 logs and runbooks were designed together (see D23); new failures will do
  worse.
- "Correct" means CI passes, not that a maintainer would approve the change.
