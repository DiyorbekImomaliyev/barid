---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0016: Feedback memory is bi-temporal facts with `SUPERSEDES`

## Context and problem statement

When a manager explains an alarm ("exams this week: the hall is meant to be cooled"), the same
alarm must not come back every hour, and it must come back when the explanation ends. An auditor
must see what Barid knew on any past date. One role must not be able to hide a fault another role
confirmed, and no note may hide a comfort or humidity breach.

## Considered options

1. A suppression list in a configuration file.
2. `Feedback` nodes with valid time and record time, and `SUPERSEDES` between versions.
3. Delete or edit the alarm when someone explains it.

## Decision outcome

Chosen option: 2, because nothing is deleted, and "in force on day d, as known on day k" is one
query.

* A note is a `Feedback` node: `kind` (`note`, `expect`, `confirm`), `text`, `valid_from` and
  `valid_to` (when the fact holds), `recorded_at` and `closed_at` (when Barid knew it), `scope`
  and `by_role`. It is `ABOUT` one place and `SILENCES` the rules it names; a rule the graph lacks
  is refused. A note with no end needs a `review_at` date.
* A newer note from the same role on the same place and rules `SUPERSEDES` the older one and closes
  it. A different role never overrides: both stay in force, and the card stays open in conflict.
* On a rule with `safety_floor = true`, a note lowers the card's rank and never suppresses it.
* `retract` closes a note and reopens its card; the earlier as-of view still shows the suppression.
* Where a note came from is a relationship, not a property ([ADR 0027](0027-memory-provenance-as-relationships.md)).
* The card builder reads notes in force through
  [`card_memory`](../../queries/commands/card_memory.cypher) and
  [`memory.py`](../../src/barid/agent/memory.py).

### Consequences

* Good, because alarms stop repeating and the audit trail keeps every version.
* Good, because the same pattern serves decision undo (ADR 0017).
* Bad, because a conflict leaves a card open until a person acts, and every open-ended note comes
  back on its review date.
* Bad, because the model cannot read notes through the catalogue: the guard reserves every entry
  that matches `ABOUT`, which `Judgment` and `Feedback` share. The model sees notes only through
  `search` (kind `note`).

### Confirmation

* `tests/agent/test_memory.py`: `test_a_newer_note_from_the_same_role_supersedes_the_older_and_both_stay`,
  `test_a_different_roles_confirm_keeps_the_card_new_in_conflict_with_both_notes`,
  `test_on_the_review_day_the_card_returns_with_review_due`,
  `test_an_expected_note_on_a_safety_floor_rule_lowers_the_rank_and_never_suppresses`,
  `test_retract_reopens_the_card_while_the_earlier_view_still_shows_the_suppression`,
  `test_a_note_naming_a_rule_the_graph_does_not_have_is_refused`.
* Checks `feedback_validity`, `feedback_scope`, `feedback_review_at`, `supersedes_same_label`,
  `supersedes_same_role` and `safety_floor_never_suppressed` on every committed store in CI.
* `tests/agent/test_command_parity.py::test_a_card_that_holds_a_comfort_breach_is_never_kept_quiet`
  checks the committed command fixture that the browser's own test
  (`web/src/lib/commands.test.ts`) checks too.

## More information

[Data model: memory](../data-model.md#memory-and-the-hash-chained-ledger),
[AI design: memory](../ai-design.md#memory).
