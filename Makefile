PYTHON := 3.12
# Keep in step with the ruff rev in .pre-commit-config.yaml
RUFF := uvx ruff@0.17.6

.DEFAULT_GOAL := help
.PHONY: help lint test

help: ## Show available commands
	@grep -E '^[a-z-]+:.*## ' Makefile | awk -F':.*## ' '{printf "  %-6s %s\n", $$1, $$2}'

lint: ## Check Python code and formatting with ruff
	$(RUFF) check --target-version py312 .
	$(RUFF) format --check --target-version py312 .

# uv run installs the project's dependencies first; uvx cannot see them
test: ## Run Python tests with pytest
	@if [ -z "$$(git ls-files -co --exclude-standard -- '*test_*.py' '*_test.py')" ]; then \
		echo "No tests yet."; \
	elif [ -f pyproject.toml ]; then \
		uv run --python $(PYTHON) --all-packages --with pytest pytest; \
	elif [ -n "$$(git ls-files -co --exclude-standard -- '*pyproject.toml')" ]; then \
		echo "Add a root pyproject.toml listing sub-projects as a uv workspace."; exit 1; \
	else \
		uvx --python $(PYTHON) pytest; \
	fi
