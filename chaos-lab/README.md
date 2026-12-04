# Chaos Lab

Breaks `shoplite` on purpose, so the agent has real CI failures to fix.

## Commands

```sh
uv run chaos list          # show all scenarios
uv run chaos inject <id>   # open a PR on shoplite with one failure
uv run chaos status        # open chaos PRs and their CI result
uv run chaos reset         # close all chaos PRs, delete chaos/* branches
```

You need `git`, a logged-in `gh`, and a `shoplite` clone next to this repo
(or set `SHOPLITE_DIR`).

## Safety

- Only `biswadip98/shoplite` is touched. The clone's `origin` is checked first.
- Only `chaos/*` branches are pushed or deleted, never `main`.
- `inject` works in a temporary worktree (a second, throwaway checkout), so your
  own checkout does not change.
- Never merge a chaos PR. Close them with `reset`.

## A scenario

A folder in `scenarios/<id>/` with two files:

- `scenario.yaml`: `id`, `title`, `service`, `expected_failing_step`, `runbook`
  (`RB-001` style, or `none` when the agent must escalate)
- `change.patch`: the break, as made by `git diff`

A patch may only change its own service folder and that service's workflow, and
it must change the folder, otherwise CI does not start.

`make test` checks every patch against your clone's `origin/main`. If it fails
after `shoplite` changes, run `git fetch` in the clone, then remake the patch.

## Known limits

- `flaky-test` fails about 9 runs in 10, so it sometimes passes.
- Branch names are random (`chaos/run-<random>`) and do not say which scenario
  they hold. Note the PR link `inject` prints if you need to match them later.
