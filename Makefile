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

test: ## Run Python tests with pytest
	@if [ -z "$$(git ls-files -co --exclude-standard -- '*test_*.py' '*_test.py')" ]; then \
		echo "No tests yet."; \
	else \
		uvx --python $(PYTHON) pytest; \
	fi
