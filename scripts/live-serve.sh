#!/usr/bin/env bash
# make live-serve: the live twin on the 2:07 a.m. scene, served read-only for the web app's Live screen.
#
#   1. Write the scene to a replay file (no broker needed).
#   2. Run the live twin on a fresh copy of qa-doh-campus-2025, replaying at LIVE_SPEED.
#   3. As soon as its folder store exists, serve it read-only on 127.0.0.1, following its commits
#      (`barid stores serve <folder store> --no-auth`), until Ctrl-C.
#
# Then open the Live screen from a page served on this machine, for example:
#   cd web && npm run dev     ->  http://localhost:5173/#/live?live=http://127.0.0.1:7474
#
# Settings:
#   LIVE_SPEED=720        event seconds per wall second (720: the 32-hour scene in about three minutes)
#   LIVE_HTTP=7474        HTTP Query API port (Bolt on LIVE_BOLT, default 7687)
#   LIVE_WORK=...         working folder (default stores/work/live/serve)
# `make live` runs the same scene over MQTT instead of a replay file.
set -euo pipefail
cd "$(dirname "$0")/.."

speed="${LIVE_SPEED:-720}"
http="${LIVE_HTTP:-7474}"
bolt="${LIVE_BOLT:-7687}"
store="qa-doh-campus-2025"
work="${LIVE_WORK:-stores/work/live/serve}"
replay="$work-scene.jsonl"
log="$(mktemp "${TMPDIR:-/tmp}/barid-live-serve.XXXXXX")"
pids=()

stop() {
  for pid in ${pids[@]+"${pids[@]}"}; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
  rm -f "$log"
}
trap stop EXIT
trap 'exit 130' INT TERM

echo "1. writing the scene to $replay"
uv run barid live publish --replay "$replay"

echo "2. live twin on a fresh copy of $store, replaying at ${speed}x"
uv run barid live run --store "$store" --work "$work" --fresh --replay "$replay" --speed "$speed" 2>"$log" &
pids+=("$!")
until grep -q '"live.started"' "$log"; do
  if ! kill -0 "${pids[0]}" 2>/dev/null; then
    cat "$log" >&2
    exit 1
  fi
  sleep 0.2
done

echo "3. serving its store read-only on 127.0.0.1:$http (Ctrl-C stops both)"
uv run barid stores serve "$work/$store" --no-auth --http "$http" --bolt "$bolt"
