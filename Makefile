# Barid developer entry points. Run `make help` for the list.
SHELL := bash
.DEFAULT_GOAL := help
export DO_NOT_TRACK := 1
# Scripts must see full CLI output, even inside agent environments.
export RELATE_AGENT_MODE := 0

.PHONY: help setup relate check lint imports format types test data stores reproduce demo live live-serve serve aura web-data web clean

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[1m%-10s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install Python deps (uv) and git hooks
	uv sync --all-extras
	uv run pre-commit install

relate: ## Install the pinned, signature-verified Relate CLI to ~/.local/bin
	scripts/install-relate.sh

check: lint imports types test ## Lint, check the import contracts, type-check and test

lint: ## Ruff lint and format check
	uv run ruff check .
	uv run ruff format --check .

# --no-cache: the import graph builds in under a second, and no cache folder lands in the tree.
imports: ## Import contracts: layers import down; analytics and the agent never import the simulator
	uv run lint-imports --no-cache --no-logo importlinter.toml

format: ## Apply ruff formatting and safe fixes
	uv run ruff format .
	uv run ruff check --fix .

types: ## Pyright (strict) on src/
	uv run pyright

test: ## Unit tests (data-dependent tests are skipped when data is absent)
	uv run pytest --cov --cov-report=term-missing:skip-covered

data: ## Download the datasets the stores and reports are built from (D001-D005, D008) and verify checksums
	for d in D001 D002 D003 D004 D005 D008; do uv run barid data fetch $$d || exit 1; done

stores: ## Build every store from data/raw and package compacted .rl bundles
	uv run barid stores build --all

reproduce: ## Rebuild the site stores from committed inputs in a scratch folder; compare with stores/FINGERPRINTS
	uv run barid stores reproduce

demo: ## Replay the recorded agent session and the live twin, offline, and print a summary (V=1: show the logs)
	@scripts/demo.sh $(if $(V),-v)

live: ## The live twin over MQTT: Mosquitto, the consumer and the 2:07 a.m. scene (needs Mosquitto or Docker)
	scripts/live.sh

live-serve: ## The live twin on the 2:07 a.m. scene from a replay (no broker), served on 127.0.0.1:7474 for the Live screen
	scripts/live-serve.sh

serve: ## Serve a store read-only on 127.0.0.1 over HTTP and Bolt (STORE=id, bundle or folder; default the portfolio)
	uv run barid stores serve $(or $(STORE),qa-doh-portfolio)

aura: ## Push the portfolio store to Neo4j Aura (AURA_ENV=credentials file); serves it locally if Aura is not reached
	scripts/push-portfolio.sh

# The hotel's core and recent stays fill most of the default node budget; 300 more keep the last
# 30 days of its 10 meters, the days Ask Barid's "Days like this" compares, and 19 more hold the
# twin's preview of each open card without displacing a point.
web-data: ## Re-export the committed stores as browser bundles (run after any store or catalogue change)
	uv run barid export stores/qa-doh-campus.rl --out web/public/data/qa-doh-campus \
		--mv-series reports/mv/campus_I1_daily.csv
	uv run barid export stores/qa-doh-hotel.rl --out web/public/data/qa-doh-hotel --max-nodes 3319
	uv run barid export stores/qa-doh-portfolio.rl --out web/public/data/qa-doh-portfolio
	uv run barid export --sample --out web/public/data/sample

web: web-data ## Build the browser explorer
	cd web && npm ci && npm run build

clean: ## Remove caches and build outputs (never data/raw or stores/)
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml htmlcov dist build web/dist
	find . -name __pycache__ -type d -prune -not -path './.venv/*' -exec rm -rf {} +
