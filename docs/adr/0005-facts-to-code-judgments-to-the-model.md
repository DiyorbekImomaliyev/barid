# ADR 0005: Facts go to code, judgments go to the model

**Status:** Accepted

## Context

A language model is good at reading evidence, connecting it to a question and explaining what
to do. It is unreliable at arithmetic and has no stake in being consistent. A facility manager
who acts on a diagnosis needs its numbers to be reproducible: the same fault must get the
same severity every time, and a saving must come from a method that can be checked.

## Decision

Each kind of statement in a diagnosis has one owner.

| Statement | Owner | Where |
|---|---|---|
| A fault exists, its severity, its first and last day | Fault rules: a Cypher binding plus a pandas condition, with NIST APAR thresholds fixed before scoring | `barid.fdd`, `queries/rules/` |
| Which equipment and zones a fault affects | Graph traversal over the supply topology | `queries/catalog/` |
| An estimated saving | A deterministic estimator per measure, with its method, inputs and assumptions | `barid.agent.savings` |
| A measured saving, its interval and verdict | M&V: TOWT baselines and ASHRAE Guideline 14 | `barid.mv` |
| CO2 and cost of a saving | Fixed conversion factors with sources, written onto the Outcome | `barid.mv.impact` |
| What the faults mean, how they connect, what to fix first | The model | `barid.agent` |

The model's structured answer (`AgentReport`) has no field for a severity or a saving
amount. It cites fault ids, entity ids, the query runs that back each claim and an estimate
id. The harness builds the `Diagnosis` from that report and copies every number in from code:
severity from the cited Fault nodes, the estimate from the estimator, and the Outcome of any
cited intervention from the graph (`barid.agent.resolve`). Ids that do not exist are listed,
not dropped.

## Consequences

* A model can be wrong about what matters, but it cannot invent a severity or a saving.
* Every number a person sees in a diagnosis traces to a rule, a query, the estimator or M&V,
  and replay re-derives it from the store.
* Estimates are labelled as estimates. Only M&V turns a saving into a measured one, and only
  M&V's verdict grades a judgment in the ledger.
* The rule thresholds are part of the code. The LBNL evaluation scores them at the declared
  values, without tuning ([reports/fdd/lbnl_eval.md](../../reports/fdd/lbnl_eval.md)).

## Confirmation

* `tests/agent/test_agent_savings_resolve.py::test_resolve_attaches_facts_from_code`
* `tests/agent/test_agent_runner_replay.py::test_the_diagnosis_takes_its_facts_from_code`
