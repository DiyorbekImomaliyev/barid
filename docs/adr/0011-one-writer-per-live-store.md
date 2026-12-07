---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0011: One writer per live store; readers follow; commands through a queue

## Context and problem statement

The live twin writes stream health, findings, cards and ledger events while people approve from
the command line and other tools read. Relate allows one writer per folder store; a second gets
"storage locked". A Python connection opened read-only sees a frozen snapshot, not new commits.

## Considered options

1. Several writers that retry on "storage locked".
2. One writer per site (`barid live run`); readers follow the folder store read-only; every other
   write is a command the writer applies.
3. A database server in front of Relate.

## Decision outcome

Chosen option: 2, because it matches Relate's model, keeps one code path for writes and makes
every write replayable.

* `barid live run` is the only writer of its folder store under `stores/work/live/`. Barid adds no
  lock of its own: Relate's writer lock is the guarantee.
* Readers follow with `relate serve --read-only=live` (`barid stores serve` on a folder store).
* `barid live command FILE` applies a command at once when the store is free. When the live twin
  holds the store, the command is written durably to `commands/pending/` and the writer applies
  it on its next flush. Commands that arrive over MQTT take the same queue.
* Every command is applied in order through `barid.agent.commands.apply`, idempotent by its id:
  the same id again is a no-op, the same id with other content is refused. Applied and refused
  files move to `applied/` and `refused/`, a refusal with its reason.

### Consequences

* Good, because no write races another, and a replayed command changes nothing.
* Good, because readers never block the writer.
* Bad, because a queued command waits for the writer's next flush.
* Bad, because a `.rl` bundle cannot be followed live; only a folder store can.

### Confirmation

* `tests/live/test_live_cli.py::test_f12_a_command_while_the_live_twin_holds_the_store_is_queued_and_applied_once`
* `tests/live/test_failure_modes.py::test_f13_a_command_queued_twice_is_applied_once` and
  `tests/live/test_failure_modes.py::test_f13_the_same_id_with_other_content_is_refused`
* `tests/live/test_failure_modes.py::test_f14_a_follower_that_lags_or_restarts_catches_up_from_the_store`
* `tests/live/test_only_commands_write.py::test_only_commands_write_decisions_and_only_the_card_builder_writes_cards`
* `tests/stores/test_serve.py::test_a_folder_store_is_followed_live`

Not tested: that a second `barid live run` on the same store is refused.

## More information

[Architecture: the live path](../architecture.md#the-live-path).
