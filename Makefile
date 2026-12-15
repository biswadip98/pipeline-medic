PYTHON := 3.12
# Keep in step with the ruff rev in .pre-commit-config.yaml
RUFF := uvx ruff@0.17.6

.DEFAULT_GOAL := help
.PHONY: help lint test agent-image agent-image-scan agent-smoke tf-check tf-scan deps-upgrade db-up db-down index retrieval eval eval-live api ui traces traces-down grafana grafana-down

help: ## Show available commands
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

lint: frontend/node_modules ## Check Python (ruff) and the dashboard (eslint, tsc)
	$(RUFF) check --target-version py312 .
	$(RUFF) format --check --target-version py312 .
	cd frontend && npm run lint && npm run typecheck

# uv run installs the project's dependencies first; uvx cannot see them
test: frontend/node_modules ## Run Python tests with pytest, and the dashboard tests
	@if [ -z "$$(git ls-files -co --exclude-standard -- '*test_*.py' '*_test.py')" ]; then \
		echo "No tests yet."; \
	elif [ -f pyproject.toml ]; then \
		uv run --python $(PYTHON) --all-packages --with pytest pytest; \
	elif [ -n "$$(git ls-files -co --exclude-standard -- '*pyproject.toml')" ]; then \
		echo "Add a root pyproject.toml listing sub-projects as a uv workspace."; exit 1; \
	else \
		uvx --python $(PYTHON) pytest; \
	fi
	cd frontend && npm test

# The agent as an AgentCore container (M8-3a, D59). ARM64 is what AgentCore runs
agent-image: ## Build the agent container image for ARM64 (agent/Dockerfile)
	docker buildx build --platform linux/arm64 -f agent/Dockerfile -t pipeline-medic-agent:dev --load .

agent-image-scan: ## trivy scan of the agent image (HIGH and CRITICAL with a fix fail)
	trivy image --severity HIGH,CRITICAL --ignore-unfixed --ignorefile .trivyignore.yaml --exit-code 1 --skip-version-check pipeline-medic-agent:dev

# One real diagnosis through the container, on this machine. S3 and Secrets Manager are a
# local stand-in (moto); GitHub and Groq are real. Usage: make agent-smoke PR=24
agent-smoke: agent-image ## Run the agent container once on a chaos PR (PR=<number>)
	@test -n "$(PR)" || { echo "Usage: make agent-smoke PR=<number>"; exit 1; }
	uv run --python $(PYTHON) --all-packages --with 'moto[server,s3,secretsmanager]>=5.1' python tests/container/smoke.py --pr $(PR)

# Terraform checks need no AWS login: `init -backend=false` never reads the state (D58)
TF_STACKS := bootstrap main
tf-check: ## Terraform: format, validate and tflint (no AWS login needed)
	terraform fmt -check -recursive infra/terraform
	@for s in $(TF_STACKS); do \
		(cd infra/terraform/$$s && terraform init -backend=false -input=false >/dev/null && terraform validate) || exit 1; \
	done
	tflint --init --config=$(CURDIR)/.tflint.hcl
	@for s in $(TF_STACKS); do tflint --config=$(CURDIR)/.tflint.hcl --chdir=infra/terraform/$$s || exit 1; done

tf-scan: ## Terraform: trivy misconfiguration scan (HIGH and CRITICAL fail)
	trivy config --severity HIGH,CRITICAL --exit-code 1 --skip-version-check infra/terraform

# Monthly, by hand (D53). Review the diff of uv.lock, then commit it on a branch.
# Upgrades only what pyproject.toml's version ranges allow
deps-upgrade: frontend/node_modules ## Upgrade Python packages in uv.lock, then run the tests
	uv lock --upgrade
	$(MAKE) test

db-up: ## Start the local Postgres with pgvector
	docker compose up -d --wait db

db-down: ## Stop it (the data is kept)
	docker compose down

index: db-up ## Load runbooks/ into the database
	uv run python -m agent.rag index

retrieval: db-up ## Test runbook search with the real model and database
	uv run --python $(PYTHON) --all-packages --with pytest pytest -m retrieval -s agent/tests/test_retrieval.py

# Replays recorded model answers: no model call, nothing to pay. Fails if a score is
# below evals/baseline.json. Needs uv, node and docker (the fixes are really checked)
eval: ## Score the agent offline on the 10 chaos cases (CI runs this)
	uv run --python $(PYTHON) --all-packages python -m evals offline

# Manual only (refuses to run in CI): real model calls, counted by the call cap
eval-live: ## Score the agent with the real model and re-record its answers
	uv run --python $(PYTHON) --all-packages python -m evals live

# 127.0.0.1 only: tokens and sessions, but plain HTTP; never open this to a network
api: db-up ## Start the API on http://127.0.0.1:8000 (docs at /docs)
	uv run uvicorn backend.app:create_app --factory --host 127.0.0.1 --port 8000

# Phoenix listens on 127.0.0.1 only and sends nothing out (D51). Run `medic diagnose`
# (or `make api`) afterwards: traces are sent only when Phoenix is already running
traces: ## Start Phoenix (trace viewer) and open it on http://127.0.0.1:6006
	docker compose --profile traces up -d --wait phoenix
	@open http://127.0.0.1:6006 2>/dev/null || xdg-open http://127.0.0.1:6006 2>/dev/null || echo "Open http://127.0.0.1:6006"

traces-down: ## Stop Phoenix (the traces are kept)
	docker compose --profile traces stop phoenix

# Grafana and Prometheus run in containers and read the API's /metrics (D54). Start
# `make api` too. Local only: Grafana listens on 127.0.0.1:3001 with no login
grafana: ## Start Grafana (Ops dashboard) and open it on http://127.0.0.1:3001
	docker compose --profile metrics up -d --wait grafana
	@open http://127.0.0.1:3001/d/pipelinemedic-ops 2>/dev/null || xdg-open http://127.0.0.1:3001/d/pipelinemedic-ops 2>/dev/null || echo "Open http://127.0.0.1:3001/d/pipelinemedic-ops"

grafana-down: ## Stop Grafana and Prometheus (the data is kept)
	docker compose --profile metrics stop grafana prometheus

# npm ci installs exactly what package-lock.json says
frontend/node_modules: frontend/package-lock.json
	cd frontend && npm ci --no-audit --no-fund
	@touch $@

# Start `make api` first. The dashboard talks to it from the server, never from the browser (D33)
ui: frontend/node_modules ## Start the dashboard on http://127.0.0.1:3000
	cd frontend && npm run dev
