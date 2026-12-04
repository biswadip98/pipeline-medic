# MCP server

Read-only tools for the agent (built in M2).

## What may be read (D20)

`mcp_server.access.Allowlist` is the only way the agent and the RAG indexer may
read files or pick a repository. It allows:

- files in the `shoplite` clone (not its `.git` folder)
- files in `runbooks/`
- the GitHub repository `biswadip98/shoplite`

Everything else is refused, including `docs/` and `chaos-lab/`, which say what
the right answers are. New readers must use `read_text`, `resolve` or
`require_repo`, and never open a path themselves.
