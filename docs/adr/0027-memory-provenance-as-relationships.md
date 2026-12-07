---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0027: A note's provenance is a relationship to the ledger event that wrote it

## Context and problem statement

A suppressed card must say who quieted it, when, why and until when, and an auditor must be able to
walk from a note to the command that wrote it and to the command that closed it. Copying the
command's id onto the note as a property is easy to write and easy to get out of step: nothing in
the graph ties the property to the hash chain.

## Considered options

1. Properties only: `closed_by` and the command id on the `Feedback` node.
2. Relationships to the ledger: `FROM` the event that wrote the note and `CLOSED_BY` the event that
   closed it, with a check that keeps the properties and the links in step.

## Decision outcome

Chosen option: 2, because the hash chain then vouches for where every note came from, and a trail
is one path query.

* Every `Feedback` has exactly one `FROM` to the `feedback_added` `LedgerEvent` that `RECORDS` it,
  timed at its `recorded_at`.
* A closed note has exactly one `CLOSED_BY`: the `feedback_retracted` event for a retraction, or the
  event the superseding note comes `FROM`. An open note has none.
* [`ledger_append`](../../queries/commands/ledger_append.cypher) writes both links in the same
  transaction as the event.
* [`agent_memory_trail`](../../queries/catalog/agent_memory_trail.cypher) walks the supersession
  chain to say why a card is quiet.

### Consequences

* Good, because a note's history is part of the audited chain and the audit pack carries it.
* Bad, because the same facts sit twice (links and properties), so a check must hold them equal.

### Confirmation

* Check `feedback_provenance` on every committed store in CI.
* `tests/agent/test_memory.py::test_every_note_comes_from_exactly_one_event_and_the_check_sees_a_missing_link`
* `tests/agent/test_memory.py::test_the_trail_says_why_a_card_is_quiet_down_the_supersession_chain`
* `tests/agent/test_memory.py::test_a_suppressed_card_says_who_when_why_and_until_when`

## More information

[ADR 0016](0016-bi-temporal-feedback-memory.md),
[data model: memory](../data-model.md#memory-and-the-hash-chained-ledger).
