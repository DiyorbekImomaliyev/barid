#!/usr/bin/env bash
# make demo: the whole offline story in one command, printed as a short summary.
#
#   scripts/demo.sh [-v]
#
#   1. Install the pinned, signature-verified Relate CLI when it is missing.
#   2. Replay the recorded agent session against the committed campus store.
#   3. Replay the live twin's 2:07 a.m. night (no broker), write the notice the facility team
#      would get, and export its browser bundle.
#
# No API key, no broker, no network after step 1. The full output of each step goes to
# stores/work/demo/*.log (an ignored folder); -v also shows it as it runs. Exits 1 on the
# first step that fails and prints the tail of its log.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

verbose=0
[[ "${1:-}" == "-v" || "${1:-}" == "--verbose" ]] && verbose=1

export DO_NOT_TRACK=1 RELATE_AGENT_MODE=0 COLUMNS=400
export PATH="$HOME/.local/bin:$PATH"
logs="stores/work/demo"
mkdir -p "$logs"

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  bold=$'\033[1m' dim=$'\033[2m' green=$'\033[32m' red=$'\033[31m' off=$'\033[0m'
else
  bold="" dim="" green="" red="" off=""
fi

# The commands below load only their own stage, and need three of the package's extras: ml (scipy),
# domain (the prayer-time library) and agent (the MCP client: a replay sends each recorded call to
# Relate's MCP server; no model and no key). Not the MQTT client: the live scene is replayed from a
# file. `uv run` installs them on a clean clone; with UV_NO_SYNC set it leaves the environment alone.
run=(uv run --no-dev --extra ml --extra domain --extra agent)

started=$SECONDS
step_start=$SECONDS
working=""

fail() {
  echo "${red}x${off} $1" >&2
  echo "${dim}--- last lines of $2 ---${off}" >&2
  tail -n 15 "$2" >&2
  echo "${dim}full log: $2${off}" >&2
  exit 1
}

# step LOGNAME COMMAND...: run a command, its output to the log (and the screen with -v).
step() {
  local log="$logs/$1.log"
  shift
  step_start=$SECONDS
  # On a terminal, name the running step; its tick line replaces this one.
  if [[ -t 1 && $verbose -eq 0 ]]; then printf '  %s…%s %s\r' "$dim" "$off" "$working"; fi
  if ((verbose)); then
    "$@" 2>&1 | tee "$log" || fail "$*" "$log"
  else
    "$@" >"$log" 2>&1 || fail "$*" "$log"
  fi
}

tick() { if [[ -t 1 ]]; then printf '\033[2K'; fi; printf '  %s✓%s %-62s %s%3d s%s\n' "$green" "$off" "$1" "$dim" "$((SECONDS - step_start))" "$off"; }
note() { printf '      %s%s%s\n' "$dim" "$1" "$off"; }
# Thousands separators, without depending on the locale.
commas() { sed -E -e ':a' -e 's/([0-9])([0-9]{3})($|,)/\1,\2\3/;ta' <<<"$1"; }

echo "${bold}Barid demo${off}  ${dim}simulated Doha campus, offline, no API key${off}"
echo

# 1. The Relate CLI -----------------------------------------------------------------------------
working="Installing the Relate CLI"
step install scripts/ensure-relate.sh
relate_version="$(relate --version 2>/dev/null | head -1 | sed 's/^relate *//')"
tick "Relate CLI ${relate_version#Relate }"
if grep -q 'signature and checksum verified' "$logs/install.log"; then
  note "installed now from the pinned release; signature and checksum verified"
else
  note "already installed; scripts/install-relate.sh installs it when missing"
fi

# 2. The Python environment ---------------------------------------------------------------------
# The first start on a machine installs the locked packages and loads every library once; the
# system checks each new native library the first time, which can take a minute on macOS.
working="Installing the Python packages and starting for the first time"
step python "${run[@]}" barid version
tick "Python environment ready"
note "locked versions from uv.lock; a first start on a new machine is slow, later ones are not"

# 3. The recorded agent session -----------------------------------------------------------------
working="Replaying the recorded agent session"
step agent "${run[@]}" barid demo
agent_log="$logs/agent.log"
steps_total="$(grep -cE '^│ +[0-9]+ +│' "$agent_log" || true)"
steps_ok="$(grep -cE '^│ +[0-9]+ +│.*│ yes +│' "$agent_log" || true)"
findings="$(grep -cE '^╭─ [0-9]+\. ' "$agent_log" || true)"
grep -q "Re-resolved diagnosis matches the recording" "$agent_log" || fail "the replayed diagnosis differs from the recording" "$agent_log"
((steps_total > 0 && steps_ok == steps_total)) || fail "only $steps_ok of $steps_total replayed steps match the recording" "$agent_log"
tick "Recorded agent session replayed on the committed campus store"
note "${steps_ok} of ${steps_total} tool calls return the recorded rows; the diagnosis matches the recording"
saving="$(grep -oE 'saving +~[0-9,]+ kWh_th' "$agent_log" | head -1 | sed -E 's/saving +//' || true)"
note "${findings} findings${saving:+; the largest estimate is ${saving} a year (simulated)}"

# 4. The live twin ------------------------------------------------------------------------------
working="Replaying the live twin's night (about a minute)"
step live "${run[@]}" barid live demo
live_text="$(tr '\n' ' ' <"$logs/live.log" | tr -s ' ')"
readings="$(grep -oE '[0-9]+ readings, [0-9]+ duplicates, [0-9]+ rejected' <<<"$live_text" | head -1 || true)"
card="$(grep -oE '3\. card [^ ]+ posted [0-9.]+ s' <<<"$live_text" | head -1 || true)"
[[ -n "$card" ]] || fail "the live twin posted no card" "$logs/live.log"
notice="$(grep -oE 'notice written to [^ :]+' <<<"$live_text" | head -1 || true)"
[[ -n "$notice" ]] || fail "the live twin wrote no notice for its card" "$logs/live.log"
grep -q '4\. exported the live store' <<<"$live_text" || fail "the live store was not exported" "$logs/live.log"
tick "Live twin replayed the 2:07 a.m. night with no broker"
note "$(commas "${readings%% *}") readings published and ingested (${readings#*readings, }; simulated)"
note "${card#3. } after its first reading, and the browser bundle holds it"
note "the facility team's ${notice}; no webhook set, so nothing left the machine"

total=$((SECONDS - started))
echo
echo "${bold}All checks pass${off} in ${total} s.  ${dim}Logs: ${logs}/*.log${off}"
echo
echo "${bold}Next${off}"
printf '  %-20s %s\n' "Open the web app" "cd web && npm ci && npm run dev"
printf '  %-20s %s\n' "Ask a question" "uv run barid agent ask \"Where is the campus wasting the most cooling?\"  ${dim}(calls the model: needs a key)${off}"
printf '  %-20s %s\n' "Verify the ledger" "uv run barid audit verify"
