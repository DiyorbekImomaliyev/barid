#!/usr/bin/env bash
# Push the portfolio store (stores/qa-doh-portfolio.rl) to Neo4j Aura and read it back; if Aura is
# not reached (paused, resuming, refused), serve the same store on 127.0.0.1 instead. Either way
# reports/portfolio/push.md says which ran. The demo and the browser never call Aura.
#
# Usage: scripts/push-portfolio.sh [CREDENTIALS_FILE]   (default: $AURA_ENV, else .env.aura)
#
# The credentials file (NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD; mode 600, git-ignored) is passed
# to `relate push` and `relate pull` by path. Nothing here reads, prints or copies it.
set -euo pipefail
cd "$(dirname "$0")/.."
export DO_NOT_TRACK=1 RELATE_AGENT_MODE=0
exec uv run barid stores push --to "${1:-${AURA_ENV:-.env.aura}}" --serve-on-failure
