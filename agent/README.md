# Agent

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
