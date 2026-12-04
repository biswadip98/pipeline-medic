# Chaos Lab results

Run on 2026-12-04: all 10 scenarios injected into `shoplite` `main` at `ee2804a`.
**10 of 10 passed.**

A scenario passes when its PR's CI fails at the expected step. The error shown is
from that run's log.

| Scenario | Expected step | Actual step | Pass/fail | PR | Error seen |
|---|---|---|---|---|---|
| `py-missing-dep` | Test with pytest | Test with pytest | pass | [#9](https://github.com/biswadip98/shoplite/pull/9) | `ModuleNotFoundError: No module named 'slugify'` |
| `py-test-failure` | Test with pytest | Test with pytest | pass | [#10](https://github.com/biswadip98/shoplite/pull/10) | `test_invalid_quantity`: `assert 201 == 422` |
| `py-lint` | Lint with ruff | Lint with ruff | pass | [#8](https://github.com/biswadip98/shoplite/pull/8) | `F401`: `os` imported but unused |
| `py-dep-conflict` | Install dependencies | Install dependencies | pass | [#7](https://github.com/biswadip98/shoplite/pull/7) | uv: no solution found when resolving dependencies |
| `docker-bad-base` | Build Docker image | Build Docker image | pass | [#3](https://github.com/biswadip98/shoplite/pull/3) | `python:3.12-slmi: not found` |
| `missing-env` | Test with pytest | Test with pytest | pass | [#5](https://github.com/biswadip98/shoplite/pull/5) | `KeyError: 'ORDER_CURRENCY'` |
| `npm-lock-drift` | Install dependencies | Install dependencies | pass | [#6](https://github.com/biswadip98/shoplite/pull/6) | `npm ci`: `cors` missing from the lock file |
| `ts-compile` | Lint with eslint and type-check | Lint with eslint and type-check | pass | [#11](https://github.com/biswadip98/shoplite/pull/11) | `TS2322` in `src/server.ts` |
| `flaky-test` | Test with pytest | Test with pytest | pass | [#4](https://github.com/biswadip98/shoplite/pull/4) | `test_order_is_fast`: timing assertion |
| `workflow-bad-action` | Set up job | Set up job | pass | [#12](https://github.com/biswadip98/shoplite/pull/12) | unable to find `astral-sh/setup-uv@v10` |

## Notes

- `chaos status` showed all 10 PRs as `failed`.
- Each result comes from a single run. `flaky-test` is random (it should fail
  about 9 runs in 10), so another run may pass.
- The PRs were then closed with `chaos reset`; their links are for reference.
