# Barid developer entry points. Run `make help` for the list.
SHELL := bash
.DEFAULT_GOAL := help
export DO_NOT_TRACK := 1
# Scripts must see full CLI output, even inside agent environments.
export RELATE_AGENT_MODE := 0

.PHONY: help setup relate check lint format types test data stores demo web-data web clean

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[1m%-10s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install Python deps (uv) and git hooks
	uv sync --all-extras
	uv run pre-commit install

relate: ## Install the pinned, signature-verified Relate CLI to ~/.local/bin
	scripts/install-relate.sh

check: lint types test ## Lint, type-check and test

lint: ## Ruff lint and format check
	uv run ruff check .
	uv run ruff format --check .

format: ## Apply ruff formatting and safe fixes
	uv run ruff format .
	uv run ruff check --fix .

types: ## Pyright (strict) on src/
	uv run pyright

test: ## Unit tests (data-dependent tests are skipped when data is absent)
	uv run pytest --cov --cov-report=term-missing:skip-covered

data: ## Download all public datasets into data/raw and verify checksums
	uv run barid data fetch --all

stores: ## Build every store from data/raw and package compacted .rl bundles
	uv run barid stores build --all

demo: ## Run the end-to-end demo against the committed stores (no API key needed)
	uv run barid demo

web-data: ## Re-export the committed stores as browser bundles (run after any store or catalogue change)
	uv run barid export stores/qa-doh-campus.rl --out web/public/data/qa-doh-campus \
		--mv-series reports/mv/campus_I1_daily.csv \
		--licence "Apache-2.0 (Barid-authored twin); ERA5 weather inputs CC BY 4.0"
	uv run barid export --sample --out web/public/data/sample

web: web-data ## Build the browser explorer
	cd web && npm ci && npm run build

clean: ## Remove caches and build outputs (never data/raw or stores/)
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml htmlcov dist build web/dist
	find . -name __pycache__ -type d -prune -not -path './.venv/*' -exec rm -rf {} +
