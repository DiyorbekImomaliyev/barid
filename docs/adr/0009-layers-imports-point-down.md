---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0009: Layers; imports point down; layers talk through the graph

## Context and problem statement

Barid grew from a campus twin into a live twin, a hotel, an inbox and a portfolio. Its modules
had import cycles (`twin` and `fdd`, `mv` and `federated`) and imports from analytics into the
simulator, which made the simulated twin look like the only possible data source. Nothing
checked the shape of the package.

## Considered options

1. A convention in the docs, checked in review.
2. Layers enforced by import-linter on every push, after a few pure module moves.
3. Separate installable packages.

## Decision outcome

Chosen option: 2, because it is the only one a machine checks on every push, and the moves were
small.

[`importlinter.toml`](../../importlinter.toml) holds two contracts:

* **Layers**, top to bottom: `cli`; `stores`, `export`, `live` (composition, the only place stages
  are wired); `agent`; `fdd`, `mv`, `federated` (analytics, independent of each other); `twin`,
  `data`, `ingest` (data sources); `features`, `stats`; `store`, `schema`, `catalog`, `paths`
  (graph access); and `obs`, `errors`, `consent`, `output`, which every package may use.
  `exhaustive = true` puts every top-level module in a layer, so a new package without a place
  fails.
* **Forbidden**: `fdd`, `mv`, `federated` and `agent` never import the simulator modules of
  `barid.twin`. Four evaluation imports of the scenario reader are exempt by name.

Layers exchange data through the graph: the agent reads the `Fault` nodes that `fdd` wrote and
never calls `fdd`.

### Consequences

* Good, because an upward import or an unplaced package fails CI.
* Good, because analytics read what any data source published, not the simulator's internals.
* Bad, because two commands moved (`barid fdd brick-coverage`) and the campus post-build hooks
  live in `fdd/hooks.py` and `mv/hooks.py`.

### Confirmation

* CI job `python` in [`ci.yml`](../../.github/workflows/ci.yml) runs
  `lint-imports --no-cache --no-logo importlinter.toml` on Linux and macOS.
* `tests/test_import_contracts.py::test_both_contracts_are_kept` runs it inside pytest.
* `tests/test_import_contracts.py::test_a_forbidden_import_breaks_its_contract` plants one
  forbidden import per rule in a scratch copy and expects exactly that contract to break, so a
  rule that can no longer fail is caught.
* `tests/test_import_contracts.py::test_every_twin_module_is_forbidden_or_named_as_not_the_simulator`
  fails on a new `barid.twin` module until it is classified.

## More information

[Architecture: layers](../architecture.md#layers-and-import-contracts).
