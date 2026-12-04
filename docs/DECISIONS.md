# Decisions

- **D1** Build with Claude Code, Claude as engineering manager. Reason: one owner for planning and quality while the user learns.
- **D2** AWS AgentCore for a 1-2 day demo, then destroy. Reason: shows a real cloud deployment without ongoing cost.
- **D3** Terraform for all infrastructure. Reason: repeatable, reviewable, and easy to destroy.
- **D4** Python backend and agent, Next.js UI. Reason: Python has the strongest agent tooling; Next.js suits a typed web UI.
- **D5** Approval bound to role + proposal hash + expiry. Reason: only the right person can approve, only that exact change, only for a limited time.
- **D6** LangGraph loop; the model has no apply tool. Reason: the model cannot execute what it has no tool for.
- **D7** Kubernetes in v2 via plugins. Reason: keeps v1 small and adds it without rewriting the core.
- **D8** Own platform + Chaos Lab + full UI. Reason: reproducible failures and a demo that runs end to end.
- **D9** Postgres + pgvector for app data and RAG; S3 for files, logs and state. Reason: one database for queries, cheap object storage for large files.
- **D10** mem0 self-hosted on the same Postgres. Reason: incident data stays with us and there is no extra database to run.
- **D11** skills.sh at build time (reviewed and pinned), runtime skill packs. Reason: third-party skills are untrusted until reviewed.
- **D12** Models: offline mock, then OpenRouter free, then Bedrock Claude Haiku for the AWS demo. Reason: free and deterministic early on, paid only for the demo.
- **D13** Target platform is a separate repo "shoplite": catalog (Python FastAPI), orders (Python FastAPI), storefront (Node + TypeScript). Reason: workflows must be at repo root; keeps fix PRs away from PipelineMedic code.
- **D14** Chaos Lab lives in pipeline-medic (`chaos-lab/`), never in shoplite. Reason: the agent must not be able to read the failure scenarios.
- **D15** 10 failures: 8 with a runbook, 2 without (flaky test, broken workflow YAML). Reason: to test escalation and the no-edit-workflows guardrail.
- **D16** The broken-workflow scenario uses a non-existent action version (replaces "broken workflow YAML" in D15). Reason: the run still starts and leaves a log for the agent to read.
- **D17** Chaos Lab tests apply patches to the real shoplite `main`; CI checks it out. Reason: catches patches that go stale.
- **D18** Chaos branch names contain the scenario id, so the agent and evals must not use branch names as evidence. Reason: it would give away the answer.
