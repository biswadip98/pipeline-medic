# MCP server

Read-only tools for the agent. Start it with `uv run python -m mcp_server`
(it talks over stdin and stdout, so it waits silently for a client).

| Tool | Returns |
|---|---|
| `get_failed_run_logs(pr_number)` | the failing step of each failed CI job, with 50 lines before it |
| `get_pr_head_commit(pr_number)` | the PR's newest commit, as a 40-character SHA |
| `get_pr_changed_files(pr_number)` | the files the PR changes |
| `read_file(path, pr_number)` | with `pr_number`: the file as it is in that PR, from GitHub. Without: a committed file from your local `shoplite` clone, as checked out |

You need a logged-in `gh`. Only `GET` requests are sent, and pull requests from
forks are refused.

Every call is written to `logs/mcp-audit.jsonl` (or `AUDIT_LOG_PATH`). All output
is redacted. Redaction works by pattern, so it cannot catch every secret.

## What may be read (D20)

`mcp_server.access.Allowlist` is the only way the agent and the RAG indexer may
read files or pick a repository. It allows:

- files in the `shoplite` clone (not its `.git` folder)
- files in `runbooks/`
- the GitHub repository `biswadip98/shoplite`

Everything else is refused, including `docs/` and `chaos-lab/`, which say what
the right answers are. New readers must use `read_text`, `resolve` or
`require_repo`, and never open a path themselves.
