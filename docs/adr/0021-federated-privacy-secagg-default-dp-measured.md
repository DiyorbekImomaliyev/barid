---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0021: Federated privacy: secure aggregation by default, client-level DP measured

Amends [ADR 0007](0007-hand-written-federated-averaging.md): data locality is no longer the only
privacy claim.

## Context and problem statement

ADR 0007 claimed data locality only. Readings never left a client's store, but the aggregator saw
every client's update, loss and weight in the clear, and an update can leak what its client trained
on. Two standard protections exist. Secure aggregation shows the aggregator only the sum of the
updates. Client-level differential privacy (DP-FedAvg, McMahan et al. 2018) bounds what the trained
model reveals about any one client, at an accuracy cost that falls only as clients are added; this
federation has seven. Each claim must say exactly what the code does, and the code is a simulation
in one process, not a deployment.

## Considered options

1. Keep ADR 0007's claim and its stated limits.
2. Secure aggregation with pairwise additive masks on by default; client-level DP-FedAvg as a
   measured option with ε reported, not the default.
3. DP on by default at a fixed ε.

## Decision outcome

Chosen option: 2, because secure aggregation costs no accuracy, and DP's cost is published as a
table rather than hidden in a default. The table shows what option 3 would cost: with seven
clients, every setting calibrated to ε = 16, 4 or 1 leaves a model far worse than a constant
forecast, and the cost stays under two points only at ε of about 700 or weaker, which promises
almost nothing ([`privacy.md`](../../reports/fl/privacy.md)).

* **Secure aggregation, on by default** ([`secagg.py`](../../src/barid/federated/secagg.py)). Each
  pair of clients shares a 128-bit seed and expands it into a mask that one adds and the other
  subtracts. Updates are 64-bit fixed-point numbers with 32 fractional bits, so the masks cancel
  exactly and the decoded sum differs from the floating-point sum only by rounding, at most
  n · 2^-33 per weight. The round records no client's loss or update norm. A missing client fails
  the round loudly (`DropoutError`): there is no dropout recovery. A cluster of one client cannot be
  masked; its rounds record `secagg = false`.
* **DP-FedAvg, offered and measured** ([`strategies.py`](../../src/barid/federated/strategies.py)).
  Each client clips its update to norm C and adds its share of Gaussian noise, N(0, σ²C²/n), before
  masking, so the sum carries N(0, σ²C²); the server divides by n, so every client counts once.
  Neighbouring federations differ in one client's data (zero-out), so a round has sensitivity C.
* **An exact accountant, no new dependency**
  ([`accountant.py`](../../src/barid/federated/accountant.py)). T Gaussian rounds at noise σ compose
  to √T/σ-GDP (Dong, Roth and Su 2022); ε at δ = 1e-5 is read from that curve. Rényi-DP (Mironov
  2017, converted as Canonne, Kamath and Steinke 2020) and zCDP (Bun and Steinke 2016) bounds are
  reported beside it.
* **The cost as a table** ([`privacy.py`](../../src/barid/federated/privacy.py)).
  `barid federated run` trains DP-FedAvg at target ε 16, 4 and 1, at noise multipliers 0.1, 0.3 and 1, and with
  clipping alone, on three seeds, on the temporal split and on leave-one-site-out cold start.
* **Privacy in the graph.** `FedRound` and `ModelVersion` in the federation store carry `secagg`,
  `clip`, `sigma`, `epsilon` (cumulative, null without DP) and `delta`, and `fl_model_lineage`
  returns them: "what privacy did this model have" is one catalogue query. The site stores' schema
  is unchanged.

### Consequences

* Good, because each privacy claim is exact and tied to a stored setting, and secure aggregation
  leaves the models as they were, up to rounding.
* Good, because the report states what a deployment adds: key agreement, a cryptographic mask
  generator, dropout recovery, authenticated channels and a discrete noise source.
* Bad, because DP that protects anyone is not usable with seven clients; the federated model's case
  stays privacy, not accuracy, and local models still forecast best.
* Bad, because ε does not cover what is disclosed in the clear (sample counts and the clustering
  signature) or hyperparameters chosen on the same data, and DP is not applied to clustered FedAvg,
  FedProx or fine-tuning. The report names each.

### Confirmation

* `tests/federated/test_privacy.py::test_masks_cancel_and_the_sum_is_exact`,
  `tests/federated/test_privacy.py::test_the_server_view_depends_only_on_the_sum_exhaustively` and
  `tests/federated/test_privacy.py::test_dropout_is_refused_loudly`
* `tests/federated/test_privacy.py::test_rdp_conversion_matches_published_values`,
  `tests/federated/test_privacy.py::test_exact_profile_matches_direct_integration` and
  `tests/federated/test_privacy.py::test_exact_epsilon_inverts_the_profile_and_is_the_tightest`
* `tests/federated/test_privacy.py::test_clipping_bounds_each_clients_contribution` and
  `tests/federated/test_privacy.py::test_one_client_moves_the_noiseless_dp_model_by_at_most_2_clip_over_n`
* `tests/federated/test_privacy.py::test_the_lineage_query_says_what_privacy_a_model_had`
* `tests/federated/test_privacy.py::test_the_epsilon_table_regenerates` and
  `tests/federated/test_privacy.py::test_the_committed_epsilon_table_agrees_with_the_accountant`

## More information

[Privacy report](../../reports/fl/privacy.md), [ML design: federated
learning](../ml-design.md#federated-learning-and-privacy),
[model card](../model-cards/federated-forecast.md).
