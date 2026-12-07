---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0028: The audit pack is a deterministic tar of a json-codec clone of the decision subgraph

## Context and problem statement

An auditor, an owner or an energy services company wants to check a site's decisions and their
proof without installing Barid, and the pack must not leak rooms, guests or time series. A whole
store is too large and holds personal-adjacent data; a PDF report cannot be verified.

## Considered options

1. Ship the whole `.rl` bundle.
2. A report document with the figures.
3. A plain tar of one folder: a README, a manifest, `SHA256SUMS` and the allow-listed decision
   subgraph as a Relate store in the open json codec.

## Decision outcome

Chosen option: 3, because stock tools (`tar`, `shasum`, `jq`) can check it, and Relate can open the
graph.

* `barid audit pack <site>` writes `<site>.audit.tar` ([`pack.py`](../../src/barid/agent/pack.py)).
  The subgraph is copied in a fixed order into a fresh store, which
  `relate clone --to-snapshot-format json` converts. The archive fixes every member's owner, mode and
  time (the chain head's), so the same store gives the same bytes.
* What the graph holds is an allow-list, label by label and field by field: the hash chain, the
  judgments with the query runs they rest on, the cards, the decisions and notes, the work orders
  with their frozen M&V plans and outcomes, the rules, the findings they are about, the provenance
  node and the site. Places, equipment and meters come as references: id, kind and name only. No
  time series, no stays and no guests.
* `verify_pack` checks, in order: the archive's shape, every file against `SHA256SUMS` and the
  manifest, the graph against its fingerprint, the chain from genesis to the published head, each
  judgment's claim against its ledger digest, and, given the store, the store's fingerprint.
* `barid export` ships the pack as a static download beside the browser bundle, with its SHA-256.
* The same codec gives `barid audit decisions`: each site's decision subgraph committed under
  `stores/decisions/`, so a decision shows as a readable git diff.

### Consequences

* Good, because a forger who recomputes every file digest still breaks the graph fingerprint or the
  chain.
* Bad, because the allow-list must be extended by hand when a shared label gains a field.

### Confirmation

* `tests/agent/test_audit_pack.py::test_the_same_store_gives_the_same_bytes`
* `tests/agent/test_audit_pack.py::test_recomputed_file_digests_still_fail_the_graph_fingerprint` and
  `tests/agent/test_audit_pack.py::test_a_forger_who_recomputes_everything_still_breaks_the_chain`
* `tests/agent/test_audit_pack.py::test_the_stock_tool_lines_check_a_pack_and_catch_a_forgery`
* `tests/agent/test_audit_pack.py::test_the_hotel_pack_shares_only_allow_listed_fields_and_no_stay`
* `tests/agent/test_decisions_committed.py::test_the_committed_clone_is_the_campus_stores_decisions`

## More information

[ADR 0018](0018-hash-chained-ledger.md),
[AI design: approvals and the ledger](../ai-design.md#approvals-and-the-ledger).
