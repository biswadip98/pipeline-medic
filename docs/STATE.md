# State

**Current milestone:** M1 Target platform: 3 microservices + GitHub Actions CI + Chaos Lab (10 failures)

## First steps
- M1-3 Inject all 10 and verify

## Done
- M0 Setup + memory system
  - Project rules (`CLAUDE.md`), state and decision logs
  - Folder skeleton
  - `.gitignore`, `.env.example`, `Makefile`, pre-commit config
  - `milestone-report` skill
- M1-0 Prep
- M1-1 `shoplite` repo green
- M1-2 Chaos Lab CLI + 10 scenarios (`chaos-lab/`), CI workflow, `ship-it` skill
  - Scenarios checked locally only; none injected on GitHub yet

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
