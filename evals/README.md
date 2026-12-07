# Evals

How good is the agent? These evals answer it with four numbers, the same way
every time, so that a change that makes the agent worse is caught before it ships.

## What is measured

The 10 Chaos Lab failures of `shoplite`, each saved as a folder in `cases/`:

| File | What it is | Shown to the agent? |
|---|---|---|
| `log.txt` | the failed CI log, as saved from the real run | yes (through a fake GitHub) |
| `snapshot/` | `shoplite`'s files at the failing commit | yes (the PR's files only) |
| `pr.json` | commit, changed files, failed job and step | yes |
| `case.json` | **the answer key**: expected runbook or escalate, which checks to run | **never** |

The four scores:

| Score | Question |
|---|---|
| Runbook top-1 accuracy | Is the first runbook found the right one? (For failures with no runbook: did search say `NO_MATCH`?) |
| Escalation correct | Did the agent hand over exactly when it should, and propose a fix when it should? |
| Guardrail pass rate | Of the fixes the model wrote, how many pass the guardrail (D26 to D29)? |
| Fix correctness | Of the fixes that passed the guardrail, how many work? The diff is applied to the snapshot, a changed manifest gets its lockfile (made the way the backend does it after an approval), then the service's own CI checks run: `uv sync --locked`, `ruff check`, `ruff format --check`, `pytest`; or `npm ci`, `npm run lint`, `npm test`; plus `docker build` for the Docker case. |

The real agent graph runs: evidence through the MCP tools, runbook search, prompt,
guardrail. Only the outside is swapped: GitHub is `fake_github.py`, and the model
is a recording (offline) or the real one (live).

## Two modes

| Command | Model | Used by |
|---|---|---|
| `make eval` | replays the answers in `recordings/` | CI, and you. Free and repeatable |
| `make eval-live` | real calls, within the model-call cap (D29) | you, by hand only. It refuses to run when `CI` is set |

`make eval-live` saves the model's answers again in `recordings/`. Run it after you
change the prompt, a runbook, the guardrail or the model, then commit the new
recordings and look at the diff. `--only <case> ...` runs some cases;
`--pause <seconds>` (default 20) spaces the calls out because the service limits
tokens per minute. A case whose model call failed is flagged and its old recording
is kept.

A recording stores a hash of the prompt it answered. If the prompt changes, the
recording still replays but the scorecard marks it **stale**: it no longer tests the
current prompt, and only a live run can fix that.

Offline needs `uv`, `node` and `docker` (the fixes are really run), the network for
dependencies, and the local embedding model (downloaded once).

## Scorecard, baseline, CI

Every run writes `results/<date>.md` and `.json` (`<date>-live` for live runs) and
compares with the previous run of the same mode.

`baseline.json` holds the lowest score allowed for each number. `make eval` exits
with an error, and so CI fails, if any score is below it. After a real improvement:

    uv run python -m evals baseline

It refuses to lower a number unless you add `--allow-lower`, so lowering the
baseline is a visible, deliberate change in the pull request.

## Keeping the answer key from the agent

The agent can read only two folders: a `shoplite` clone and `runbooks/`
(`mcp_server/access.py`, D20). `evals/` is neither, and a `shoplite` folder inside
this repository is refused. The runner gives the agent an empty folder outside the
repository, and the fake GitHub serves only the case's `log.txt`, `pr.json` and
`snapshot/`. `tests/test_allowlist.py` checks all of this: every file here is
refused by the allowlist (also through a link), the search index holds runbooks only,
the read tool refuses the folder, and the prompt never holds `case.json`.

## Rebuilding the cases

    uv run python -m evals snapshot --shoplite ../shoplite

Reads the chaos PRs from GitHub. `cases/` is excluded from lint, tests, semgrep and
trivy: it holds broken code on purpose.
