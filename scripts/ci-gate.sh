#!/usr/bin/env bash
# Run every queries/checks invariant against every committed store through the stock Relate CLI.
#
# Each store is opened read-only (a writable open would rewrite the bundle) and each statement
# gets a 30 s budget (exit 7 when it runs out). A check returns the rows that break it, so zero
# rows is a pass. The script also proves no bundle changed while it ran. Exits 1 on any failure.
#
# Usage: scripts/ci-gate.sh [STORES_DIR]   (default: stores/; RELATE_BIN overrides `relate`)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STORES="${1:-$ROOT/stores}"
RELATE="${RELATE_BIN:-relate}"
export DO_NOT_TRACK=1 RELATE_AGENT_MODE=0

command -v jq >/dev/null || { echo "ci-gate: jq is required" >&2; exit 2; }
shopt -s nullglob
bundles=("$STORES"/*.rl)
checks=("$ROOT"/queries/checks/*.cypher)
((${#bundles[@]})) || { echo "ci-gate: no .rl bundles in $STORES" >&2; exit 1; }
((${#checks[@]})) || { echo "ci-gate: no checks in $ROOT/queries/checks" >&2; exit 1; }

before="$(shasum -a 256 "${bundles[@]}")"
echo "ci-gate: $("$RELATE" --no-agent-mode --version | head -n 1); ${#checks[@]} checks x ${#bundles[@]} stores"

failures=0
for bundle in "${bundles[@]}"; do
  for check in "${checks[@]}"; do
    label="$(basename "$bundle") $(basename "$check" .cypher)"
    status=0
    out="$("$RELATE" --no-agent-mode query --database "$bundle" --read-only --mode json --max-rows 0 \
      --timeout 30s <"$check" 2>&1)" || status=$?
    if ((status)); then
      echo "FAIL $label: relate exited $status${out:+: ${out:0:300}}"
      failures=$((failures + 1))
    elif ! rows="$(jq -e '.data | length' <<<"$out" 2>/dev/null)"; then
      echo "FAIL $label: not a JSON result: ${out:0:300}"
      failures=$((failures + 1))
    elif ((rows)); then
      echo "FAIL $label: $rows violation(s)"
      failures=$((failures + 1))
    else
      echo "pass $label"
    fi
  done
done

if [[ "$(shasum -a 256 "${bundles[@]}")" != "$before" ]]; then
  echo "FAIL a committed bundle changed while the gate ran"
  failures=$((failures + 1))
fi
if ((failures)); then
  echo "ci-gate: $failures failure(s)"
  exit 1
fi
echo "ci-gate: all checks pass on every store; no bundle changed"
