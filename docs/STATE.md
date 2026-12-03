# State

**Current milestone:** M1 Target platform: 3 microservices + GitHub Actions CI + Chaos Lab (10 failures)

## First steps
1. Agree the 3 services: names, what each does, language.
2. Decide where the CI workflows live and how Chaos Lab breaks them safely.
3. Build the first service with tests, and make `make test` install its dependencies.
4. Add GitHub Actions CI for that service and get it green.
5. List the 10 failures, then add the other 2 services.

## Done
- M0 Setup + memory system
  - Project rules (`CLAUDE.md`), state and decision logs
  - Folder skeleton
  - `.gitignore`, `.env.example`, `Makefile`, pre-commit config
  - `milestone-report` skill

## Next
- M2 Agent core (CLI): model provider switch, read-only MCP tools + secret redaction, RAG, LangGraph flow
- M3 Vertical slice: ONE failure fixed end to end through the API
- M4 Dashboard (Next.js) + GitHub login + RBAC
- M5 Execution + verification: PR, merge, re-run CI, audit log, mem0 writes on green
- M6 Security tests + evals in CI
- M7 Observability (Phoenix traces, token/cost panel)
- M8 Terraform + AWS AgentCore demo, then destroy
- M9 Showcase: README, diagram, demo video
- v2 Kubernetes failures skill pack
