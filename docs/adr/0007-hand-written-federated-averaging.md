# ADR 0007: Hand-written federated averaging in numpy

**Status:** Accepted

## Context

Barid trains a day-ahead chilled-water forecaster across building stores without moving
readings between them (ADR 0001). The experiment needs FedAvg, FedProx, clustered FedAvg
and local fine-tuning, a fixed set of seeds, provenance written to the federation store, and
privacy claims that say exactly what the code does.

General federated-learning frameworks bring a client-server runtime, their own process
model and features (secure aggregation, differential privacy) whose guarantees depend on
configuration Barid would not use. Claiming a guarantee because a framework offers it would
be wrong.

## Decision

Write the federation code by hand, in numpy (`barid.federated`):

* a small multilayer perceptron (4,289 parameters) with its own forward and backward pass
  (`model.py`);
* FedAvg, FedProx, clustered FedAvg (clients grouped by a signature computed from their
  store's metadata) and fine-tuning (`strategies.py`); a new client finds its nearest
  member by vector search in the federation store;
* a LightGBM reference trained locally and pooled, as the non-federated baselines
  (`gbm.py`);
* Diebold-Mariano tests with the Harvey-Leybourne-Newbold correction for the comparisons
  (`dm.py`);
* every round, client contribution and model version written to the federation store as
  provenance (`federation.py`).

## Consequences

* The privacy claim is exact and small: readings never leave a client's store. There is no
  differential privacy and no secure aggregation, and the report says so in its threat
  model.
* The whole experiment runs in one process with fixed seeds (`barid federated run`), so it
  reproduces exactly.
* The result is reported as it came out. Local LightGBM beats every federated model; FedAvg
  loses to pooling; federation's value here is that a new client with no history gets a
  forecast on a par with pooled training without anyone pooling data
  ([reports/fl/results.md](../../reports/fl/results.md)).
* Moving to a production framework later would change transport and orchestration, not the
  graph provenance model.

## Confirmation

* `tests/federated/test_federated_core.py::test_fedavg_records_every_round_and_is_deterministic`
* `tests/federated/test_federated_core.py::test_dm_matches_hand_computation_at_horizon_one`

[ADR 0021](0021-federated-privacy-secagg-default-dp-measured.md) amends the privacy claim above:
updates now reach the server through secure aggregation by default, and client-level differential
privacy is offered and its cost measured.
