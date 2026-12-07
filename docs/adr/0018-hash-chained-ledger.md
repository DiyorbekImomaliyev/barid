---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0018: The ledger is hash-chained, with a published head and `barid audit verify`

## Context and problem statement

The ledger records what the model claimed, what a person decided and what measurement and
verification (M&V) found. An auditor must be able to tell whether it changed after the fact.
Graph nodes alone can be edited without a trace.

## Considered options

1. Plain ledger nodes, trusting the git history of the bundle.
2. A hash chain: each `LedgerEvent` stores `prev_hash` and its own `hash`; the head is published;
   `barid audit verify` recomputes it.
3. An external transparency log.

## Decision outcome

Chosen option: 2, because it needs no new service and makes a change after publication visible.

* An event is `E-<site>-<seq>` with `seq`, `kind`, `subject`, `at`, `payload_json`, `prev_hash` and
  `hash`. The hash is `sha256:` and the SHA-256 of the canonical JSON of the event without its hash
  ([`audit.py`](../../src/barid/agent/audit.py), [`digest.py`](../../src/barid/agent/digest.py)).
  Event 0 is a genesis whose `prev_hash` is all zeros.
* Kinds: `judgment_written`, `card_created`, `decided`, `feedback_added`, `feedback_retracted`,
  `outcome_recorded`, `graded`.
* [`ledger_append`](../../queries/commands/ledger_append.cypher) appends only at the head and links
  `PREV` to the event before and `RECORDS` to the subject; a fork returns no row and is refused.
* A build writes the chain in a fixed order, so it is reproducible. The head is stamped on
  `Bundle.ledger_head`, which the content fingerprint in `stores/FINGERPRINTS` covers.
* `barid audit verify` checks every event's position, kind, id, link and hash, and that the
  published head is in the chain. The check `ledger_chain_shape` checks the `PREV` links.

### Consequences

* Good, because an edited, removed or relinked event fails verification and names the first bad
  event.
* Bad, because it proves only that the ledger did not change after its head was published. Someone
  with write access can build a whole new chain; a head published in git or in an audit pack is
  what shows it.

### Confirmation

* `tests/agent/test_audit.py::test_a_tampered_copy_fails_naming_the_first_bad_event` (a changed
  payload byte, a changed time, a removed event, a changed `prev_hash`, a wrong published head)
* `tests/agent/test_audit.py::test_the_committed_ledger_verifies`
* `tests/agent/test_contract.py::test_the_chain_appends_only_at_its_head`
* CI job `graph-checks` in [`ci.yml`](../../.github/workflows/ci.yml) runs `barid audit verify` and
  the check `ledger_chain_shape` on every committed store, on Linux and macOS.

## More information

[ADR 0028](0028-audit-pack-json-codec-clone.md) (the audit pack),
[AI design: approvals and the ledger](../ai-design.md#approvals-and-the-ledger).
