---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0012: Ingest is MQTT QoS 1, idempotent, in event time, Parquet first

## Context and problem statement

The live twin receives readings over MQTT. Messages arrive twice, late, out of order, malformed
or not at all, and the service can stop at any instruction. The graph and the Parquet series
cannot share one transaction. A visitor must still be able to run the demo with no broker.

## Considered options

1. QoS 0, wall-clock windows, graph first.
2. QoS 1 with a persistent session; idempotent on stream and time; event time with an allowed
   lateness; Parquet first, the graph derived from it; acknowledge after the segment is durable;
   dead letters with reasons.
3. Exactly-once delivery through a streaming platform.

## Decision outcome

Chosen option: 2, because duplicates become harmless, a replay at any speed gives the same graph,
and no extra platform is needed.

* The consumer subscribes at QoS 1 with a persistent session and acknowledges by hand
  ([`ingest/mqtt.py`](../../src/barid/ingest/mqtt.py)).
* Each message is checked against a typed contract that forbids extra fields
  ([`ingest/wire.py`](../../src/barid/ingest/wire.py),
  [`reading.schema.json`](../../queries/contract/reading.schema.json)). The gate
  ([`ingest/gate.py`](../../src/barid/ingest/gate.py)) judges each reading in event time:
  accepted, revised, late (more than 2 hours behind), duplicate or rejected (unknown stream,
  another site, out of range for its unit, off the stream's clock, ahead of the site clock). Late
  and rejected messages go to `late/` and `rejects/` with a reason; nothing is dropped silently.
* A segment is written to a temporary file, flushed, synced, renamed and its folder synced
  ([`ingest/segments.py`](../../src/barid/ingest/segments.py)). The broker's acknowledgement follows
  the durable segment; the graph commit follows that. On restart the service derives the graph
  again from its last durable position.
* `make demo` replays the same feed through the same code with no broker; `make live` runs
  Mosquitto.

### Consequences

* Good, because every failure is a deterministic test that compares graph fingerprints.
* Good, because the demo needs no broker.
* Bad, because a reading more than 2 hours late never changes the graph; it is kept in `late/`.

### Confirmation

* `tests/live/test_failure_modes.py`: duplicates (F1), shuffles (F2), late within and beyond the
  allowed lateness (F3, F4), fuzzed payloads (F5), an unknown stream (F6), a silent stream (F7) and
  crashes between segment and commit (F10, F11) each end with the fingerprint of a clean run.
* `tests/live/test_crash.py::test_f9_twenty_kills_at_random_points_leave_the_fingerprint_of_one_clean_run`
* `tests/live/test_mqtt.py::test_f8_the_broker_going_down_mid_night_loses_nothing_and_doubles_nothing`
  (an in-process broker).
* `tests/live/test_gate.py::test_f17_a_reading_stamped_ahead_of_the_site_clock_is_rejected_and_moves_nothing`
* CI: [`live.yml`](../../.github/workflows/live.yml) runs `tests/live` with no broker, and a second
  job runs `make live` against Mosquitto.

## More information

[Architecture: the live path](../architecture.md#the-live-path).
