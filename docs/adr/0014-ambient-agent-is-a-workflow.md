---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0014: The ambient agent is a workflow, not a free agent loop

## Context and problem statement

Every finding gets an inbox card that says what is wrong and what to do. Findings arrive around
the clock from the live twin. A free agent session per card would be slow, costly, hard to replay
and useless without an API key, and many visitors have none.

## Considered options

1. A free agent session per finding, with tools.
2. A workflow: code gathers a fixed evidence pack with catalogue queries, one structured model call
   with no tools words the card, and a code fallback card stands when there is no model, no budget
   or an answer the grader refuses.
3. Template cards only.

## Decision outcome

Chosen option: 2, because it gives a model-worded card at a fraction of an Ask session's cost, and
every finding still gets a complete card without a model.

* The card itself (title, place, value in kWh first, work order, rank) is computed by code in
  [`inbox.py`](../../src/barid/agent/inbox.py), so the CLI and the browser show the same words.
* [`workflow.py`](../../src/barid/agent/workflow.py) builds the evidence pack by running the card's
  query chips through the same guard and recorder an Ask session uses; makes at most one call with
  no tools (`max_turns=2`, a $0.25 cap, a $5.00 daily budget); and keeps the text only when the
  grader finds it cites a fact of the pack, names the card's finding, names no unknown id and
  states no number the pack lacks. Anything else leaves the fallback card, with the reason.
* A card's `text_source` is `model` when a recorded judgment explains it, `fallback` otherwise
  ([`card_upsert`](../../queries/commands/card_upsert.cypher)).

**Partly built:** no build or live path calls the workflow's model step yet, and no card call is
recorded, so every card that no Ask session explains carries the fallback text. The daily budget
is held in memory, not in the store. A refused answer goes straight to the fallback, with no retry.

### Consequences

* Good, because "no key" gives a useful card, not an error.
* Good, because a recorded card call would replay like any session.
* Bad, because the model cannot fetch more evidence for a card; a person uses Ask for that.

### Confirmation

* `tests/agent/test_workflow.py::test_the_evidence_pack_runs_the_card_chips_as_guarded_recorded_calls`
* `tests/agent/test_workflow.py::test_a_grounded_answer_becomes_the_card_text_and_its_record_replays`
* `tests/agent/test_workflow.py::test_an_answer_the_grader_refuses_leaves_the_fallback_card`
* `tests/agent/test_workflow.py::test_the_fallback_card_is_complete_without_a_model` (no model, over
  budget, the next day, a broken backend)
* `tests/agent/test_workflow.py::test_a_card_call_has_no_tools_and_may_only_answer`
* The `tests` job of [`live.yml`](../../.github/workflows/live.yml) runs the two fallback tests as
  the live twin's failures F15 and F16.

## More information

[AI design](../ai-design.md#what-is-a-workflow-and-where-the-model-judges).
