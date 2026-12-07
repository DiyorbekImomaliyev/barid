# ADR 0008: Committed data is licence-clean

**Status:** Accepted

## Context

Barid ships its stores in the repository so that anyone can query them without downloads.
Everything committed is redistributed, so every byte must come from a source whose licence
allows that, with attribution.

Some useful datasets have no licence: the Mortar Brick models and the Qatar University
dataset (QUD) are published without one. No licence means no permission to redistribute.
Building Data Genome 2 exists in two releases: the Zenodo v1.0 record is CC BY 4.0, while
the later GitHub copy is CC BY-SA 4.0 and differs in its weather file.

## Decision

* Committed stores, streams and reports derive only from CC BY 4.0 sources (Building Data
  Genome 2 v1.0 from Zenodo, LBNL FDD data sets, ERA5 through Open-Meteo, the Building
  TimeSeries dataset) or from data Barid authored (the simulated campus).
* Mortar, QUD and Overture (ODbL) are used for local experiments only, and none of their
  data is committed. The Brick coverage report gives Mortar results in aggregate only.
* Each dataset has a manifest (`src/barid/data/manifests/`) with its citation, licence,
  source URL, pinned sizes and SHA-256 checksums. `barid data fetch` verifies every file,
  and the BDG2 builders refuse any variant but `zenodo-v1.0`.
* Every store states its own provenance: the build stamps a `Bundle` node with title,
  licence and sources, and BDG2 stores also record source and licence on the Site node.
* Attributions are in `NOTICE` and [docs/data.md](../data.md).

## Consequences

* The repository can be made public without clearing data rights first.
* Results on Mortar and QUD cannot be shown as stores, only described.
* A dataset is added by writing its manifest first; a builder that reads an unregistered file
  is a review failure.

## Confirmation

* `tests/data/test_data_registry.py::test_committed_manifest_is_consistent`
* `tests/data/test_data_registry.py::test_licences_that_forbid_committing_say_so`
* `tests/data/test_data_registry.py::test_bdg2_defaults_to_the_cc_by_zenodo_release`
