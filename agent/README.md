# Agent

## Diagnose a failed pull request

```sh
make index                      # once, and after changing a runbook
uv run medic diagnose --pr 8    # a shoplite PR number
```

You need a logged-in `gh`, a `shoplite` clone and Docker. The agent only reads:
it changes nothing in `shoplite` or on GitHub and never re-runs CI. It writes its
own two files under `logs/`: the result and the MCP audit log.

The steps are a LangGraph graph (`flow.py`): a list of steps that share one
state. A step that settles the outcome jumps straight to "save".

| Step | File | What happens |
|---|---|---|
| collect | `evidence.py` | logs, changed files and file contents, through the MCP tools only |
| search | `flaky.py`, `rag/` | possible flaky test or `NO_MATCH`: escalate, without asking a model |
| propose | `propose.py` | evidence and the best runbook go to the model, which returns a `Proposal` |
| guard | `guardrail.py` | checks in code, listed below |
| save | `flow.py` | `logs/proposals/<pr>-<time>.json` |

**Outcomes:** `proposed` (passed every check, still needs a human), `escalated`
(no fix) and `rejected` (the model's fix failed a check). Only `proposed` may
ever be applied.

**Guardrail:** the runbook ID is the one search found; only existing files under
`services/` are edited, never `.github/`; the diff is at most 50 lines, matches
`files_changed`, holds no secret or `[REDACTED]`, and passes `git apply --check`
on a temporary copy of the PR's files.

**Limits**
- With the default `mock` provider every run escalates: no model is asked.
- With `openrouter` or `groq`, redacted logs and code are sent to that service.
- `groq` needs `GROQ_API_KEY` and `GROQ_MODEL` in `.env`; `LLM_PROVIDER=groq` picks it.
  A 429 means its rate limit: wait a little and run again.
- A fix cannot add or delete files, and most lockfile changes exceed 50 lines.
- The guardrail cannot tell whether a fix is right, for example one that weakens
  a test. A human has to read it.
- The flaky check is a rule of thumb on words such as `perf_counter`.
- The result records the PR's head commit. A push during the run makes the fix
  `rejected`; a push after it makes the result out of date.
- A fix cannot carry a lockfile, so changes to `pyproject.toml` or `package.json`
  still need `uv lock` or `npm install` by a human. See `docs/agent-results.md`.

## Runbook search

```sh
make index                                  # runbooks/ into the local database
uv run python -m agent.rag search some.log  # up to 3 chunks, or NO_MATCH
make retrieval                              # test on the saved logs, prints scores
```

`make index` and `make retrieval` start Postgres with Docker. The first run
downloads the database image and the embedding model. Run `make index` again
after changing a runbook.

**Embedding model:** `all-MiniLM-L6-v2`. An embedding is a list of numbers that
stands for the meaning of a text; similar texts get similar numbers. This model
is small (about 90 MB), free, runs on an ordinary CPU and sends nothing anywhere.

**Score:** `(similarity + signature) / 2`. A signature is a typical log line from
a runbook's Symptoms section: start the bullet with the line in backticks, and use
`<name>` or `...` for the parts that vary. With the threshold at 0.55, a runbook
needs a signature in the log to match; similarity ranks the matches.

**Limits**
- Similarity alone cannot reject a failure that has no runbook.
- An error worded differently from every Symptoms line gives `NO_MATCH`.
- A flaky test cannot be told from a real one in a single log. The saved one
  matches nothing only because its assertion is not an `==` comparison.
- The 10 saved logs were used to design this, so passing on them does not show
  how it does on new failures.
