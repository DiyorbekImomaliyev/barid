#!/usr/bin/env bash
# The five-minute judge path, in order, timed, stopping at the first error.
#
#   scripts/judge-path.sh
#
#   1. check      the checkout is a clean clone with the committed stores and the tools it needs
#   2. python     the locked Python environment (uv)
#   3. relate     the pinned, signature-verified Relate CLI
#   4. demo       make demo: the recorded agent session and the live twin, offline
#   5. queries    three catalogue queries (a path, the vector index, full-text search) through the
#                 stock `relate` CLI on a committed store, read-only
#   6. ledger     barid audit verify: every ledger chain recomputed from its genesis
#   7. web        npm ci, the production build, served locally, one page and its data fetched
#
# Prints a table of step times and the total, and exits 1 above JUDGE_BUDGET seconds (default
# 300). The table is also written to JUDGE_TIMINGS (default stores/work/judge-path/timings.md)
# and, on GitHub Actions, to the job summary.
#
# Settings: JUDGE_BUDGET=300  JUDGE_ALLOW_DIRTY=1 (accept local changes)  JUDGE_TIMINGS=file
#           UV_NO_SYNC=1 (leave the Python environment as it is: a developer's own checkout)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ROOT="$PWD"

budget="${JUDGE_BUDGET:-300}"
timings="${JUDGE_TIMINGS:-$ROOT/stores/work/judge-path/timings.md}"
logs="$ROOT/stores/work/judge-path"
mkdir -p "$logs"
export DO_NOT_TRACK=1 RELATE_AGENT_MODE=0
export PATH="$HOME/.local/bin:$PATH"

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  bold=$'\033[1m' dim=$'\033[2m' green=$'\033[32m' red=$'\033[31m' off=$'\033[0m'
else
  bold="" dim="" green="" red="" off=""
fi

# The demo needs three extras: ml, domain and agent (the MCP client its replay talks to Relate
# through; no model and no key). Not the MQTT client.
extras=(--extra ml --extra domain --extra agent)
uvrun=(uv run --no-dev "${extras[@]}")
names=()
seconds=()
started=$SECONDS
server_pid=""

mmss() { printf '%d:%02d' "$(($1 / 60))" "$(($1 % 60))"; }

cleanup() {
  [[ -n "$server_pid" ]] && kill "$server_pid" 2>/dev/null || true
}
trap cleanup EXIT

report() {
  local total=$((SECONDS - started)) i verdict
  {
    echo "| Step | Seconds |"
    echo "| --- | ---: |"
    for i in "${!names[@]}"; do echo "| ${names[$i]} | ${seconds[$i]} |"; done
    echo "| **Total** | **${total}** (${budget} allowed) |"
    echo
    echo "$(uname -sm), $(getconf _NPROCESSORS_ONLN 2>/dev/null || echo '?') cores; load:$(uptime | sed 's/.*load averages*://')"
  } >"$timings"
  echo
  echo "${bold}Judge path${off}"
  for i in "${!names[@]}"; do
    printf '  %s✓%s %-44s %s%7s%s\n' "$green" "$off" "${names[$i]}" "$dim" "$(mmss "${seconds[$i]}")" "$off"
  done
  verdict="within the ${budget} s budget"
  ((total > budget)) && verdict="over the ${budget} s budget"
  printf '  %-46s %s%7s%s  %s\n' "Total" "$bold" "$(mmss "$total")" "$off" "$verdict"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    {
      echo "### Judge path"
      cat "$timings"
    } >>"$GITHUB_STEP_SUMMARY"
  fi
  return 0
}

# step NAME COMMAND...: time a command; its output goes to a log and, only on failure, the screen.
step() {
  local name="$1" log t0=$SECONDS
  shift
  log="$logs/$(tr -c 'a-z0-9\n' '-' <<<"$name").log"
  echo "${dim}> ${name}${off}"
  if ! "$@" >"$log" 2>&1; then
    echo "${red}x${off} ${name} failed; last lines of ${log}:" >&2
    tail -n 25 "$log" >&2
    report
    exit 1
  fi
  names+=("$name")
  seconds+=("$((SECONDS - t0))")
}

show() { sed 's/^/    /' "$logs/$(tr -c 'a-z0-9\n' '-' <<<"$1").log"; }

check_clone() {
  git rev-parse --is-inside-work-tree >/dev/null || return 1
  local tool
  for tool in git uv node npm curl; do
    command -v "$tool" >/dev/null || { echo "missing tool: $tool"; return 1; }
  done
  if [[ -z "${JUDGE_ALLOW_DIRTY:-}" && -n "$(git status --porcelain)" ]]; then
    echo "the checkout has local changes (JUDGE_ALLOW_DIRTY=1 accepts them):"
    git status --short
    return 1
  fi
  local bundles
  bundles="$(find stores -maxdepth 1 -name '*.rl' | wc -l | tr -d ' ')"
  ((bundles >= 3)) || { echo "expected the committed .rl stores, found $bundles"; return 1; }
  echo "clean checkout at $(git rev-parse --short HEAD) with $bundles committed stores"
}

python_env() {
  if [[ -n "${UV_NO_SYNC:-}" ]]; then
    echo "UV_NO_SYNC is set: the Python environment is used as it is"
  else
    uv sync --locked --no-dev "${extras[@]}"
  fi
}

web_page() {
  (cd web && npm ci --no-audit --no-fund && npm run build)
}

serve_and_fetch() {
  local port base
  port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])' 2>/dev/null || echo 4173)"
  base="http://127.0.0.1:${port}"
  (cd web && exec node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port "$port" --strictPort) \
    >"$logs/web-server.log" 2>&1 &
  server_pid=$!
  local waited=0
  until curl -fsS -o /dev/null "$base/"; do
    ((waited++ < 60)) || { echo "the web server did not answer on $base"; cat "$logs/web-server.log"; return 1; }
    sleep 0.5
  done
  curl -fsS "$base/" | grep -q '<div id="root"' || { echo "the page has no app root"; return 1; }
  curl -fsS "$base/data/index.json" | grep -q '"' || { echo "the store index is empty"; return 1; }
  echo "served $base/ and fetched the page and its store index"
  kill "$server_pid" 2>/dev/null || true
  server_pid=""
}

step "1 clone state" check_clone
step "2 python environment (uv sync)" python_env
step "3 relate cli (pinned, signature-verified)" scripts/ensure-relate.sh
step "4 make demo" make demo
show "4 make demo"
step "5 three catalogue queries (relate cli)" "${uvrun[@]}" python scripts/judge_queries.py
show "5 three catalogue queries (relate cli)"
step "6 barid audit verify" "${uvrun[@]}" barid audit verify
step "7 web: npm ci and build" web_page
step "8 web: serve and fetch a page" serve_and_fetch

total=$((SECONDS - started))
report
((total <= budget)) || exit 1
