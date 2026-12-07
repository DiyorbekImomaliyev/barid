---
status: proposed
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0021: Federated privacy: secure aggregation by default, client-level DP measured

Would amend [ADR 0007](0007-hand-written-federated-averaging.md). Not built.

## Context and problem statement

ADR 0007 claims data locality only. The federated report states what this does not give
([`results.md`](../../reports/fl/results.md), threat model): no differential privacy (DP), no
secure aggregation, weights and losses in the clear, and every client's update visible to the
aggregator. With 7 clients, client-level DP at a small ε is likely to cost much accuracy.

## Considered options

1. Keep ADR 0007's claim and its stated limits.
2. Secure aggregation with pairwise additive masks on by default; client-level DP-FedAvg as a
   measured option with ε reported, not the default.
3. DP on by default at a fixed ε.

## Decision outcome

Proposed: option 2, because secure aggregation costs no accuracy, and DP's cost would be published
as a curve rather than hidden in a default.

* Secure aggregation: pairwise masks from per-pair seeds, all 7 clients present (no dropout
  recovery). The claim would be: in this simulation the aggregator sees only masked updates, and
  their sum is exact.
* DP: each client's update clipped to a norm and noised, ε from an accountant at δ = 1e-5, reported
  for several noise levels on the temporal and cold-start splits over 5 seeds.
* Each `ModelVersion` would store its privacy settings.

**Not built:** [`src/barid/federated/`](../../src/barid/federated/) has no masking and no noise;
the `ModelVersion` nodes the federation store writes carry no privacy setting. The report's threat
model is the claim that holds today.

### Consequences

* Good, because each privacy claim would be tied to a stored setting.
* Bad, because the DP curve is likely to show the federated model losing further to local
  LightGBM, which already wins without it.

### Confirmation

Once built, a privacy test file under `tests/federated` must show: masked updates sum to the plain
sum exactly; one client's masked update differs from its plain update; the accountant's ε for a
known noise level and round count matches a hand computation; and every `ModelVersion` in the
federation store has its privacy fields. Today
`tests/federated/test_federated_store.py::test_federation_store_answers_provenance_questions`
confirms only what the store records.

## More information

[ML design: federated learning](../ml-design.md#federated-learning-and-privacy),
[model card](../model-cards/federated-forecast.md).
