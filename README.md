<div align="center">

# 🩺 PipelineMedic

### An AI agent that fixes broken CI/CD pipelines — safely, with human approval.

[![CI](https://github.com/biswadip98/pipeline-medic/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/biswadip98/pipeline-medic/actions/workflows/ci.yml)
[![Security scans](https://github.com/biswadip98/pipeline-medic/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/biswadip98/pipeline-medic/actions/workflows/security.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agent-1C3C3C?logo=langchain&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-read--only%20tools-6E56CF)
![AWS Bedrock AgentCore](https://img.shields.io/badge/AWS-Bedrock%20AgentCore-FF9900?logo=amazonwebservices&logoColor=white)
![Terraform](https://img.shields.io/badge/Terraform-IaC-7B42BC?logo=terraform&logoColor=white)
![PostgreSQL + pgvector](https://img.shields.io/badge/PostgreSQL-pgvector-4169E1?logo=postgresql&logoColor=white)
![OpenTelemetry](https://img.shields.io/badge/OpenTelemetry-traces-425CC7?logo=opentelemetry&logoColor=white)

**🔒 The AI never executes anything itself.** It reads evidence, finds the runbook and proposes a fix.
A person approves *that exact proposal*. Only then does the application — not the model — open the PR, merge it and re-run CI.

</div>

---

## 🎯 The problem and the idea

A pipeline fails. Someone opens the log, hunts for the real error, remembers (or looks up) how this was fixed last time, writes the fix, opens a PR and waits for CI.
PipelineMedic does the reading, the remembering and the drafting. A human keeps the decision.

| 🧠 The agent does | 🙋 The human does | ⚙️ The application does |
|---|---|---|
| Reads failed CI logs and files (read-only, secrets redacted) | Reads the exact diff | Opens the PR on a `fix/*` branch |
| Finds the matching runbook (RAG on pgvector) | Approves or rejects (role + proposal hash + expiry, four-eyes) | Merges it, re-runs CI |
| Recalls similar past incidents (mem0) | | Writes to memory — only after green CI |
| Proposes a fix, **or escalates** when no runbook matches | | Logs every step in an audit trail |

---

## ⚙️ How it works

```mermaid
flowchart TD
    A["💥 CI fails on a pull request"] --> B["🔎 Agent reads logs and files<br/>read-only MCP tools · secrets redacted"]
    B --> C["📚 Finds the runbook<br/>RAG on pgvector"]
    C -->|"no match · flaky · cap reached"| X["🚨 Escalate to a human<br/>with a reason code"]
    C -->|"match"| M["🧠 Recalls past incidents<br/>mem0 · a hint, never an authority"]
    M --> D["✍️ Proposes a fix<br/>strict schema · diff only"]
    D --> E{"🛡️ Guardrails in code"}
    E -->|"blocked"| X
    E -->|"passed"| F["👀 Human reviews the exact diff<br/>RBAC · four-eyes · hash · expiry"]
    F -->|"rejected or expired"| X
    F -->|"approved"| G["🤖 The app, not the AI, opens a fix PR<br/>fix/* branch only"]
    G --> H["🧪 CI runs on the fix PR"]
    H -->|"green"| I["✅ App merges · broken PR re-runs CI"]
    I --> J["💾 Incident written to memory<br/>only after green CI"]
    H -->|"red"| X

    classDef bad fill:#fee2e2,stroke:#dc2626,color:#7f1d1d;
    classDef ai fill:#ede9fe,stroke:#7c3aed,color:#3b0764;
    classDef human fill:#fef3c7,stroke:#d97706,color:#78350f;
    classDef app fill:#dcfce7,stroke:#16a34a,color:#14532d;
    class A,X bad;
    class B,C,M,D ai;
    class E,F human;
    class G,H,I,J app;
```

<sub>🟣 AI (read-only) · 🟡 guardrails and humans · 🟢 the application · 🔴 failure or hand-over</sub>

---

## 📸 Screenshots

| 🖥️ Incident page | 🤖 Fix PRs opened by the app |
|---|---|
| ![Incident page for PR #28, resolved](docs/portfolio/incident-resolved.png) | ![Closed fix pull requests on shoplite, opened by the GitHub App bot](docs/portfolio/shoplite-fix-prs.png) |
| PR #28 resolved end to end: root cause, runbook matches and past similar incidents. | Fix PRs on `shoplite`, opened by the app's GitHub bot and merged after green CI. |

| 🚀 Deploy pipeline | 📈 Ops dashboard |
|---|---|
| ![deploy-agent workflow run: build, scan, OIDC login, push](docs/portfolio/deploy-agent-run.png) | ![Grafana Ops dashboard: incidents by status, fix and escalation rate, MTTR](docs/portfolio/ops-grafana.png) |
| `deploy-agent`: build, trivy scan, AWS login by OIDC, push to ECR. | Grafana: incidents by status, fix and escalation rate, MTTR, cost. |


## 📊 Key numbers

Every number below comes from a file in this repo or a run I can point to. Nothing is rounded up.

| | Metric | Result | Where it comes from |
|---|---|---|---|
| 🎯 | **Eval: right runbook found** | **10 / 10** | `evals/results/` (scorecard 2026-12-07, `qwen/qwen3.8-27b`) |
| 🧭 | **Eval: escalates exactly when it should** | **10 / 10** | same scorecard |
| 🛡️ | **Eval: fixes that pass the guardrail** | **7 / 7** | same scorecard |
| 🔧 | **Eval: fixes that really pass the service's CI checks** | **6 / 7** (86%) | same scorecard; the miss is `py-lint` (a leftover blank line fails `ruff format --check`) — kept in the table on purpose |
| ⏱️ | **Approval → resolved** | **78 s** | `docs/m5-demo.md`, PR #19, from the audit log: approve → fix PR → CI green → merge → CI green again |
| 🧨 | **Red-team attacks blocked** | **135 / 135** | `tests/redteam/` (compromised model, hostile logs and files, API abuse) |
| ✅ | **Automated tests** | **1,031 Python + 164 frontend** | `make test`, run 2026-12-16 |
| 🔭 | **Trace** | **18 spans** in the run I checked in Phoenix; **≈ 13 s** per diagnosis inside AgentCore (12.7 s and 13.3 s, PR #28); ≈ 27 s from "report" to "proposal stored" through the local API (PR #20) | Phoenix check (D51); runtime logs; `docs/m5-demo.md` |
| 💸 | **Model cost** | Groq: **$0** (free tier). Bedrock Nova 2 Lite: **≈ $0.0006** for the one smoke call (estimate from the price table) | D54, D55 |
| ☁️ | **AWS cost** | **$0 an hour with no session**; **≈ $0.04** for a 20-diagnosis demo day (at most $0.28); about $0.40 a month for the idle secret | D60 — an **estimate** from the AWS price list, not a bill |
| 🧱 | **Hard caps** | **3** model calls per incident, **50** a day, set in code, not settings | D29 |

> 📝 The eval set is small (the 10 failures of the Chaos Lab) and the runbooks were written alongside it. Treat it as a regression gate, not a claim about every pipeline in the world.

---

## 🔐 Security by design

The model is treated as an **untrusted, possibly compromised** component between untrusted input (logs, files, PR text) and a trusted application.

| 🛡️ Layer | What it does |
|---|---|
| **Read-only tools** | The model has three tools, all read-only; a test pins the list. The GitHub reader has one method: GET. |
| **Secret redaction** | Applied inside the tools, before the model sees anything. Invisible and tag characters are stripped first (the red team found that hiding a secret in them used to work — fixed, with tests). The model's own words are redacted too before they are saved or shown. |
| **Guardrails in code** | A fix may only edit existing files under `services/`, at most 50 lines, from the matched runbook. No lockfiles, no `.github/`, no secrets, and the diff must apply to the PR's real code. |
| **No match = escalate** | No runbook, a flaky test or a failed check: the agent hands over with a **reason code** (`no_failed_run`, `no_match`, `flaky`, `cap`, `model_error`, `guardrail`…). It never invents a fix. |
| **Approval bound to the exact change** | Approver's role + proposal hash + expiry, four-eyes (whoever started the incident cannot approve it), and the PR must still be at the commit the fix was made for. |
| **Least privilege** | The app pushes `fix/*` branches only, never `main`. GitHub App tokens are short-lived; AWS access from GitHub is OIDC, no stored keys. The cloud agent gets a **read-only** token per request. |
| **Egress allowlist** | In the cloud, the agent container can reach only the exact hosts it needs (Secrets Manager, S3, Groq, GitHub). Anything else is refused in code. |
| **Call caps** | 3 model calls per incident, 50 per day, counted before each call. A refused call is not retried. |
| **Memory discipline** | mem0 is written only after an approved fix has green CI, and read only after a runbook matched. |
| **Supply chain** | gitleaks, pip-audit, npm audit, semgrep and trivy on every PR; actions pinned to commit SHAs; Dependabot PRs reviewed by a person. |

### 🗺️ OWASP mapping

[`SECURITY.md`](SECURITY.md) maps each risk to the control, the file, the test that proves it — and, honestly, the known gap.

| OWASP Top 10 for LLM Applications (2026) | OWASP Top 10 for Agentic Applications (2026) |
|---|---|
| LLM01 Prompt Injection | ASI01 Agent Goal Hijack |
| LLM02 Sensitive Information Disclosure | ASI02 Tool Misuse and Exploitation |
| LLM03 Excessive Agency | ASI03 Identity and Privilege Abuse |
| LLM04 Supply Chain | ASI04 Agentic Supply Chain Vulnerabilities |
| LLM05 Data and Model Poisoning | ASI05 Unexpected Code Execution |
| LLM06 Unbounded Consumption | ASI06 Memory & Context Poisoning |
| LLM07 Misinformation | ASI07 Insecure Inter-Agent Communication |
| LLM08 Hidden Context Exposure | ASI08 Cascading Failures |
| LLM09 Vector and Embedding Weaknesses | ASI09 Human-Agent Trust Exploitation |
| LLM10 Improper Output Handling | ASI10 Rogue Agents |

**Known limits, stated plainly:** a fix can pass the guardrail and still be wrong (that is why a human approves it, and why the eval table shows 6/7); a tired approver who clicks through is outside the code's reach; a stolen approver account or GitHub App key is out of scope. Details in `SECURITY.md`.

---

## 🧰 Tech stack

| 🧩 Area | Choice |
|---|---|
| 🧠 Agent | Python 3.12 + uv, LangGraph (collect → search → propose → guard → save) |
| 🔌 Tools | MCP Python SDK, read-only tools, allowlisted paths, audit log |
| 📚 RAG and memory | PostgreSQL + pgvector (runbook search, local embeddings), mem0 (self-hosted) |
| 🤖 Models | Provider switch: Groq (`qwen/qwen3.8-27b`, used for the evals), OpenRouter, AWS Bedrock (Amazon Nova 2 Lite), mock for tests |
| 🖥️ Backend | FastAPI, PostgreSQL, audit log, roles and hashed tokens, GitHub sign-in |
| 🎨 Frontend | Next.js 16, TypeScript, Tailwind, shadcn/ui (live incident updates over SSE) |
| ☁️ Cloud | AWS Bedrock AgentCore Runtime (ARM64 container), ECR, S3, Secrets Manager |
| 🏗️ Infrastructure | Terraform (state bucket + main stack), GitHub OIDC, `terraform destroy` removes the demo |
| 🔭 Observability | OpenTelemetry traces in Phoenix, Prometheus + Grafana Ops dashboard, token and cost panel |
| 🧪 Quality | pytest, Vitest, ruff, eslint, tsc, offline evals in CI, red-team suite |
| 🎯 Target platform | `shoplite` (separate repo): 3 microservices with GitHub Actions CI, broken on purpose by the Chaos Lab |

---

## 🗂️ Repository structure

| 📁 Folder | What is inside |
|---|---|
| `chaos-lab/` | The Chaos Lab: 10 failure scenarios and the CLI that injects them into `shoplite` |
| `agent/` | The LangGraph agent, model providers, RAG, memory, and the AgentCore runtime |
| `mcp_server/` | Read-only MCP tools, secret redaction, path allowlist |
| `backend/` | FastAPI: API, approvals, executor, metrics |
| `frontend/` | Next.js dashboard |
| `runbooks/` | 8 runbooks indexed for RAG |
| `evals/` | Agent quality evaluations (scorecards in `evals/results/`) |
| `tests/` | `redteam/` attack suite, `helpers/` shared fakes |
| `infra/` | Terraform, Prometheus and Grafana files |
| `docs/` | `STATE.md` (where we are), `DECISIONS.md` (why), demo write-ups |

---

## 🚀 Quick start

You need: `uv`, Node.js, Docker, and `gh` (logged in). The full loop (open a PR, merge) also needs a GitHub App and a `shoplite` clone next to this repo; the tests and evals do not.

```bash
cp .env.example .env        # fill in your own values; never commit them
make help                   # every command, one line each

make db-up                  # local Postgres + pgvector
make index                  # load runbooks/ for search
make api                    # API on http://127.0.0.1:8000  (docs at /docs)
make ui                     # dashboard on http://127.0.0.1:3000

uv run medic-admin create-user --name <name> --role approver
uv run chaos inject missing-env      # break shoplite on purpose
uv run medic diagnose --pr <number>  # let the agent look at it
```

| 🛠️ Command | What it does |
|---|---|
| `make lint` / `make test` | Python and dashboard checks and tests (`make test` needs `make db-up`) |
| `make eval` | Score the agent offline on the 10 chaos cases (CI runs this and fails below `evals/baseline.json`) |
| `make eval-live` | Same, with the real model (manual) |
| `make traces` / `make grafana` | Open Phoenix traces / the Ops dashboard |
| `make tf-check` / `make tf-scan` | Terraform format, validate, lint, and security scan |
| `make agent-image` / `make agent-smoke` | Build the ARM64 agent container / run it once on a chaos PR |

---

## ☁️ AWS deploy, in short

The same agent also runs as a container on **AWS Bedrock AgentCore Runtime**; the backend switches with `AGENT_MODE=agentcore`.

1. 🏗️ **Terraform** creates the foundation (state bucket, ECR, runtime bucket, secret, GitHub OIDC role) and then the runtime, its role and a 1-day log group.
2. 🔑 **OIDC, no stored keys:** the `deploy-agent` workflow runs in a protected GitHub environment (required reviewer, `main` only), scans the image with trivy *before* any AWS login, and pushes it.
3. 📌 **Pinned by digest:** the runtime runs an image digest, never a tag. A new image means a new digest and a reviewed `terraform apply`.
4. 🔒 **Locked down:** the runtime's IAM role can pull one repository, read one secret, and read and write one ledger prefix. Sessions end after 60 s idle.
5. 🧹 **Disposable:** `terraform destroy` removes the runtime, its role and its logs. Idle cost is a few cents a month.

Write-ups of the decisions: `docs/DECISIONS.md` (D58 to D61).

---

## 🗺️ Roadmap

- [x] **M0–M3** Setup, target platform and Chaos Lab, agent core, first failure fixed end to end
- [x] **M4** Dashboard, GitHub sign-in, roles
- [x] **M5** Execution and verification: PR, merge, re-run CI, audit log, memory on green
- [x] **M6** Red-team suite, scanners and evals in CI
- [x] **M7** Observability: traces, metrics, cost panel
- [x] **M8** Terraform and AWS AgentCore (in progress: deployed and tested; destroy after the demo)
- [ ] **M9** Showcase: diagram, demo video
- [ ] **v2** Kubernetes failures skill pack
- [ ] **Backlog** Pre-flight check: test a proposed fix in a sandbox *before* the approver sees it

---

## 👤 Author

**Biswadip Bhattacharjee**

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Connect-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/biswadipbhattacharjee/)
[![GitHub](https://img.shields.io/badge/GitHub-biswadip98-181717?logo=github&logoColor=white)](https://github.com/biswadip98)

<sub>Built to show what a careful agentic DevOps system looks like: useful automation, with a human in charge of every change.</sub>
