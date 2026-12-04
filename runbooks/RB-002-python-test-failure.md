# Python test assertion failure

**ID:** RB-002

## Symptoms
- Tests are collected and run, then some fail.
- `E       assert <actual> == <expected>`
- `FAILED tests/<file>::<test> - AssertionError`
- `==== 1 failed, <n> passed ====`

## Likely causes
- A code change altered behaviour by mistake (most common).
- Behaviour was changed on purpose and the test was not updated.
- A boundary, default or validation rule was edited.

## Diagnosis
1. Read the failing test: what rule does it protect?
2. Compare actual with expected in the log.
3. Look at the diff for the code that the test exercises.
4. Reproduce in the service folder: `uv run pytest -k <test> -vv`.
5. Check the PR description for an intended behaviour change.

## Safe fix
- Fix the application code so the existing rule holds again.
- Change a test only when the new behaviour is clearly intended and stated.
  Say so in the fix PR.
- Run the whole suite, not just the failed test.

## Do NOT
- Delete, skip or `xfail` the test.
- Loosen the assertion until it passes.
- Special-case the test's input in application code.
- Re-run CI until it goes green.

## Escalate when
- It is unclear whether the code or the test is right.
- The same commit sometimes passes and sometimes fails, or the assertion
  depends on timing or randomness. This runbook does not cover that.
- The failure involves money, permissions or stored data.
