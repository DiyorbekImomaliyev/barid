---
status: accepted, partly built
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0022: Graph-content fingerprints and `make reproduce`

## Context and problem statement

"Reproducible" needs a check. Hashing each `.rl` file fails: `relate clone` never writes the same
bytes twice, and a writable open by Relate 1.4 rewrites a committed bundle. Relate also visits rows
in a different order from one version to the next.

## Considered options

1. SHA-256 of each `.rl` file.
2. A digest of the graph's content, stamped on the bundle and committed in `stores/FINGERPRINTS`;
   `make reproduce` rebuilds and compares.
3. No fingerprint; rely on tests.

## Decision outcome

Chosen option: 2, because it is stable across clones and row order and changes with any change of
content.

* The fingerprint ([`agent/fingerprint.py`](../../src/barid/agent/fingerprint.py)) is a digest of
  every node by label and key with its properties, and every relationship by its endpoints' ids,
  independent of creation order and internal ids. A changed value is named by group and by node.
* [`stores/FINGERPRINTS`](../../stores/FINGERPRINTS) has one line per committed bundle: the
  fingerprint, the node and relationship counts, and the Relate and schema versions.
  `barid stores build` rewrites the line of each store it builds;
  `barid stores fingerprint --check` compares the bundles with the file.
* Committed stores are opened read-only everywhere. A build writes a work folder, then
  `relate clone` packs it.
* `make reproduce` rebuilds the three site stores (`qa-doh-campus`, `qa-doh-campus-2025`,
  `qa-doh-hotel`) in an empty scratch folder and compares each with its line.

**Partly built:** `make reproduce` covers the site stores only, not the portfolio, BDG2, federation
or LBNL stores. `stores/FINGERPRINTS` has no line for `qa-doh-portfolio.rl`, so
`tests/stores/test_fingerprints.py::test_every_committed_store_has_one_line` and the reproduce
job's `--check` step fail until a `barid stores fingerprint --write` is committed.

### Consequences

* Good, because anyone can show a site bundle matches its inputs.
* Bad, because a full rebuild takes minutes, so the reproduce job runs only when the source, the
  stores or the lock file change.

### Confirmation

* `tests/stores/test_fingerprints.py::test_the_same_graph_has_one_fingerprint_in_every_layout`
* `tests/stores/test_fingerprints.py::test_creation_order_and_internal_ids_do_not_matter`
* `tests/stores/test_fingerprints.py::test_a_changed_value_is_named_by_group_and_by_node`
* `tests/stores/test_fingerprints.py::test_reproduce_builds_only_in_an_empty_scratch_folder` and
  `tests/stores/test_fingerprints.py::test_reproduce_compares_a_rebuild_with_the_committed_line`
* `tests/stores/test_read_only.py` opens every committed bundle and checks its bytes are unchanged.
* [`reproduce.yml`](../../.github/workflows/reproduce.yml) runs
  `barid stores fingerprint --check`, then `make reproduce`, on a clean Linux runner.

## More information

[Architecture: quality attributes](../architecture.md#quality-attributes).
