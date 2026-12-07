---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0017: Approvals are commands with a preview, a diff and undo by supersession

## Context and problem statement

A person approves or dismisses each inbox card. They must see what an approval will change before
they act, be able to take it back, and leave a record that cannot be quietly edited. The hosted
app is a static site with no server.

## Considered options

1. Approvals edit the graph in place; undo deletes the change.
2. Approvals are commands (`approve`, `dismiss`, `withdraw`, `note`, `expect`, `confirm`,
   `retract`), each with a dry-run preview, and undo by a new decision that supersedes the old.
3. A hosted backend that takes approvals from the web.

## Decision outcome

Chosen option: 2, because every decision is replayable, nothing is deleted, and the browser can
apply the same command to its own copy.

* A command is one JSON object checked against
  [`command.schema.json`](../../queries/contract/command.schema.json): an id, a kind, a target card,
  a role (not a person's name) and a time, plus a reason code for a dismissal (`expected_use`,
  `already_fixed`, `wrong`, `not_now`). Its keys are the parameters of the statement in
  [`queries/commands/`](../../queries/commands/) that applies it, so Python and the browser bind it
  the same way.
* `apply` runs that statement and the ledger append in one transaction; a statement that returns
  no row is a refusal and writes nothing ([`commands.py`](../../src/barid/agent/commands.py)).
* Preview and diff apply the command in a transaction, read back what changed, then roll back.
* Undo: an approval is withdrawn by a `withdraw` decision that `SUPERSEDES` it; a note is
  retracted. Dismiss, withdraw and retract are final.
* Every card states in one sentence what approving does (`effect_text`).
* `barid audit decisions` writes each site's decision subgraph as a json-codec clone under
  `stores/decisions/`, so a committed decision shows as a readable git diff.
* On the hosted site a visitor's decision goes to their own browser copy only.

**Partly built:** the preview says, in words and as the graph change, what a command writes; it
does not yet show the kWh, money and carbon effect of an approval over the coming days.
Edit-then-approve (one bounded parameter) is not built; its properties are declared and unused.

### Consequences

* Good, because an approval is reversible and auditable, and the web shows the whole loop.
* Bad, because decisions on the hosted copy are not shared; real approvals need the CLI.

### Confirmation

* `tests/agent/test_commands.py`: `test_a_preview_says_what_will_change_and_leaves_the_store_as_it_was`,
  `test_undo_withdraws_an_approval_and_retracts_a_note`,
  `test_an_approval_writes_a_decision_and_one_ledger_event_once`,
  `test_a_refused_command_writes_nothing_and_says_why`,
  `test_a_dismissal_without_a_pick_list_reason_code_is_refused`.
* Checks `dismiss_has_reason` and `judgment_has_action` on every committed store in CI.
* `tests/agent/test_command_parity.py::test_the_sequence_covers_every_outcome_and_a_valid_chain`
  and `web/src/lib/commands.test.ts` hold Python and the browser to one fixture.
* `tests/test_schema.py::test_edit_then_approve_fields_are_unused`
* `web/e2e/your-copy.spec.ts`: a decision on the visitor's copy survives a reload and a reset
  removes it.

## More information

[AI design: approvals](../ai-design.md#approvals-and-the-ledger).
