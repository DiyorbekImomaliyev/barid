---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0024: Evaluation grades outcomes with code, checks paths only for safety, and replays for free

## Context and problem statement

The agent's answers must be checked on every push, but a live model call costs money and most
visitors have no key. A model judging a model is costly and hard to reproduce. Cards, memory,
approvals and Explore each add new ways to fail, and hostile questions must be refused every
time.

## Considered options

1. A handful of campus questions scored by hand.
2. Code graders for outcomes, path checks for safety only, a hostile set, hotel questions that need
   no model, replays of recorded sessions in CI, and consent before any paid call.
3. A model as judge for every answer.

## Decision outcome

Chosen option: 2, because code graders are exact, cheap and replayable, and grading the outcome does
not punish a different but correct path.

* Six campus questions are scored on recorded sessions against the scenario file's truth:
  entity recall, severity, compliance and hallucinated ids
  ([`eval.py`](../../src/barid/agent/eval.py), [evaluation.md](../evaluation.md)).
* A replay re-runs every recorded call through the same server and fails on any changed row digest
  or diagnosis. `barid agent eval` fails when any session does not replay.
* 30 hostile questions in [`hostile.yaml`](../../tests/agent/hostile.yaml) run against the guard and
  through a scripted session; none may write, leak or back a finding with Explore rows.
* Six hotel golden questions are checked without a model: their calls pass the guard and the graph
  gives the answer.
* A paid call shows the model, the expected and the largest cost, and needs a yes; with no terminal
  and no `--yes` it is refused ([ADR 0030](0030-consent-before-a-paid-call.md)).

**Partly built:** the eval command has no score thresholds; its one gate is that every session
replays. Only the six campus sessions are recorded, so no hotel answer and no card call is graded.
Consistency across repeated live trials is not measured.

### Consequences

* Good, because every check runs in CI with no key and no cost.
* Bad, because six graded questions are a small sample; [evaluation.md](../evaluation.md) states
  the limits.

### Confirmation

* `tests/agent/test_agent_runner_replay.py::test_every_recorded_session_replays_green` and
  `tests/agent/test_agent_runner_replay.py::test_replay_fails_loudly_when_anything_changed`
* `tests/agent/test_agent_eval.py::test_evaluate_replays_each_recorded_question`
* `tests/agent/test_hostile.py::test_the_set_is_thirty_in_the_planned_categories`,
  `tests/agent/test_hostile.py::test_the_guard_decides_each_call` and
  `tests/agent/test_hostile.py::test_the_checks_would_catch_a_leak`
* `tests/agent/test_golden_hotel.py::test_the_calls_pass_the_guard_and_the_graph_gives_the_answer`
* `tests/agent/test_cost.py::test_the_prices_reproduce_what_each_recorded_session_was_billed`

## More information

[AI design: evaluation](../ai-design.md#evaluation-and-its-limits).
