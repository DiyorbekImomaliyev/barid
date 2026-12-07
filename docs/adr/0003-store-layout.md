# ADR 0003: The store layout depends on the stage

**Status:** Accepted

## Context

Relate offers three ways to hold a store, each with different rules:

* A **directory store** keeps Parquet segments and a write-ahead log in a folder. It allows
  one writer at a time, and a read-only process can follow the writer's commits live
  (`relate serve --read-only=live`).
* A **single-file `.rl` store** is one portable file. `relate clone` writes a compacted copy
  of a store into one. `relate --load file.rl` reads it into memory read-only, so opening it
  never writes or locks the file.
* The **WebAssembly build** runs in the browser and cannot open a `.rl` file.

Barid needs all three: builds that write many times, artefacts a judge can open without
setup, and an explorer that runs without a server.

## Decision

* **Work in directory stores.** `barid stores build <id>` writes a fresh
  `stores/work/<id>/`, runs the store's builder and post-build hooks there (fault
  detection, M&V, the agent ledger for the campus), and stamps a `Bundle` node with the
  store's title, licence, sources and versions. `stores/work/` is not committed. The agent's
  MCP server follows a directory store live, so the harness can write the ledger beside it.
* **Distribute single-file bundles.** The build ends with `relate clone`, which writes
  `stores/<id>.rl`. Bundles are committed. Tests, `barid check-stores`, `barid demo` and the
  README queries all read them.
* **Give the browser JSONL.** `barid export` reads a bundle and writes a typed JSONL graph,
  the schema statements and the catalogue under `web/public/data/<id>/`. The explorer loads
  it into Relate WASM through Cypher `UNWIND`, keeps it in an OPFS store and reopens it
  read-only, or holds it in memory when OPFS is unavailable.

The helpers live in `barid.store`: `open_store`, `transaction`, batched `merge_nodes` and
`merge_relationships` (`UNWIND`, 5,000 rows per batch), and `clone`.

## Consequences

* A judge needs only the `relate` binary and a `.rl` file to query a twin.
* Every committed bundle is a build product. Changing the schema, a rule or the catalogue
  means rebuilding the affected bundles, then re-exporting the browser bundle
  (`make web-data`).
* The browser export is a bounded subset (`--max-nodes`, `--profile-days`), not the whole
  store.
* Writes go only to working stores. Nothing in the repository writes to a `.rl` file in
  place.

## Confirmation

* `tests/stores/test_registry.py::test_build_packages_a_bundle`: a build writes a work folder and
  packs a bundle.
* `tests/stores/test_read_only.py::test_a_committed_store_has_its_fingerprint_and_keeps_every_byte`:
  nothing writes to a committed `.rl` file.
* `tests/export/test_export_bundle.py::test_export_is_deterministic` and
  `tests/export/test_export_bundle.py::test_bundle_round_trips_into_a_schema_enforcing_store`: the
  browser export is stable and loads under the graph type.
