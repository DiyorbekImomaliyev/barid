#!/usr/bin/env bash
# make live: the 2:07 a.m. scene over MQTT, end to end.
#
#   1. Start Mosquitto (a local binary, else Docker) with deploy/mosquitto/.
#   2. Run the live twin on a fresh copy of qa-doh-campus-2025 as the broker's consumer.
#   3. Publish the scene at LIVE_SPEED event seconds per second (QoS 1).
#   4. When the twin has been quiet for LIVE_IDLE seconds it stops, exports the live store as a
#      browser bundle and lists the cards of the run that the bundle holds.
#
# Everything started here is stopped on exit. Settings:
#   LIVE_BROKER=host:port   broker address (default localhost:1883)
#   LIVE_START_BROKER=0     use a broker that is already running
#   LIVE_SPEED=3600         event seconds per wall second
#   LIVE_IDLE=20            seconds of quiet before the twin stops
#   LIVE_WORK=...           working folder (default stores/work/live/qa-doh-campus-2025)
set -euo pipefail
cd "$(dirname "$0")/.."

broker="${LIVE_BROKER:-localhost:1883}"
speed="${LIVE_SPEED:-3600}"
idle="${LIVE_IDLE:-20}"
store="qa-doh-campus-2025"
work="${LIVE_WORK:-stores/work/live/$store}"
card="C-ahu_cooling_on_weekend:LH-AHU-1:20260102T0100"
log="$(mktemp "${TMPDIR:-/tmp}/barid-live.XXXXXX")"
compose=""
pids=()

stop() {
  for pid in ${pids[@]+"${pids[@]}"}; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
  if [ -n "$compose" ]; then docker compose -f deploy/mosquitto/compose.yaml down >/dev/null 2>&1 || true; fi
  rm -f "$log"
}
trap stop EXIT
trap 'exit 130' INT TERM

if [ "${LIVE_START_BROKER:-1}" = 1 ]; then
  if command -v mosquitto >/dev/null 2>&1; then
    mosquitto -c deploy/mosquitto/mosquitto.conf &
    pids+=("$!")
  elif command -v docker >/dev/null 2>&1; then
    docker compose -f deploy/mosquitto/compose.yaml up -d
    compose=1
  else
    echo "make live needs a broker: install Mosquitto (brew install mosquitto, apt install mosquitto)" >&2
    echo "or Docker, or run one yourself and set LIVE_BROKER=host:port LIVE_START_BROKER=0." >&2
    exit 2
  fi
fi
host="${broker%:*}"
port="${broker##*:}"
for _ in $(seq 100); do
  if (exec 3<>"/dev/tcp/$host/$port") 2>/dev/null; then break; fi
  sleep 0.1
done

echo "1. live twin on a fresh copy of $store, consuming mqtt://$broker"
uv run barid live run --store "$store" --work "$work" --fresh --mqtt "$broker" \
  --idle-exit "$idle" --export "$work-bundle/$store" 2>"$log" &
consumer=$!
pids+=("$consumer")
until grep -q '"mqtt.subscribed"' "$log"; do
  if ! kill -0 "$consumer" 2>/dev/null; then
    cat "$log" >&2
    exit 1
  fi
  sleep 0.2
done

echo "2. publishing the scene at ${speed}x"
uv run barid live publish --mqtt "$broker" --speed "$speed"

echo "3. waiting for the live twin to go quiet (${idle} s)"
wait "$consumer"
if ! grep '"card.posted"' "$log" | grep -qF "$card"; then
  echo "the scene's card $card was not posted" >&2
  tail -n 20 "$log" >&2
  exit 1
fi
echo "4. $card is in the inbox; the live store is exported to $work-bundle/$store"
