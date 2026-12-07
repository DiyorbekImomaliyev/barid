# Architecture decision records

Each record states a decision Barid made, the options weighed, and the test or CI job that fails
when the code drifts from it. Records from 0009 use MADR 4, as ADR 0025 sets out.

| ADR | Title | Status | In one line |
|---|---|---|---|
| [0001](0001-one-store-per-building.md) | One Relate store per building | superseded by 0010 | The store boundary is the privacy boundary; the site, not the building, became that boundary |
| [0002](0002-graph-for-context-parquet-for-series.md) | The graph holds context, Parquet holds the raw series | accepted | Hourly readings stay in Parquet; the graph holds topology, daily profiles and findings |
| [0003](0003-store-layout.md) | The store layout depends on the stage | accepted | Folder stores for work, `.rl` bundles for distribution, JSONL for the browser |
| [0004](0004-brick-aligned-graph-type.md) | A Brick-aligned schema, enforced by Relate's graph type | accepted | The graph type refuses invalid writes; checks hold what it cannot |
| [0005](0005-facts-to-code-judgments-to-the-model.md) | Facts go to code, judgments go to the model | accepted | Every number in an answer comes from code, never from the model's text |
| [0006](0006-guarded-agent.md) | A guarded agent | accepted, amended by 0015 | Read-only MCP, catalogue-only Cypher, replayable sessions |
| [0007](0007-hand-written-federated-averaging.md) | Hand-written federated averaging in numpy | accepted, amended by 0021 | FedAvg, FedProx and clustering in numpy; data locality was the only privacy claim |
| [0008](0008-licence-clean-committed-data.md) | Committed data is licence-clean | accepted | Only redistributable data is committed, each dataset with a manifest |
| [0009](0009-layers-imports-point-down.md) | Layers; imports point down | accepted | import-linter holds the layers and keeps analytics off the simulator |
| [0010](0010-one-store-per-site-plus-portfolio.md) | One store per site, plus a portfolio store | accepted | Site stores hold the detail; the portfolio holds aggregates only and is the one pushed to Aura |
| [0011](0011-one-writer-per-live-store.md) | One writer per live store | accepted | `barid live run` writes; readers follow; other writes are queued commands |
| [0012](0012-ingest-idempotent-event-time-parquet-first.md) | Ingest is QoS 1, idempotent, in event time, Parquet first | accepted | Duplicates, shuffles, late data and crashes end with the fingerprint of a clean run |
| [0013](0013-one-schema-campus-and-hotel.md) | One schema for campus and hotel | accepted, partly built | Expected use behind one query; the hotel stores occupancy, not guests |
| [0014](0014-ambient-agent-is-a-workflow.md) | The ambient agent is a workflow | accepted, partly built | Code builds every card; one model call may word it; the model step is not wired yet |
| [0015](0015-tools-are-relate-mcp-behind-the-guard.md) | Tools stay Relate's MCP server behind the guard | accepted | `--read-only --safe`, a 10 s budget on every call, typed parameters |
| [0016](0016-bi-temporal-feedback-memory.md) | Feedback memory is bi-temporal | accepted | Notes have valid and record time, supersede within a role, never hide a safety floor |
| [0017](0017-approvals-preview-diff-undo.md) | Approvals with preview, diff and undo | accepted, partly built | Commands with a rolled-back dry run and undo by supersession; no energy what-if yet |
| [0018](0018-hash-chained-ledger.md) | A hash-chained ledger | accepted | Every event hashes the one before; `barid audit verify` names the first bad one |
| [0019](0019-explore-guards-and-repair.md) | Explore has three guards and one repair | accepted, partly built | Text guard, Relate's plan, the safe server; rows are never a finding |
| [0020](0020-calibrated-savings-intervals.md) | Calibrated savings intervals | accepted | `verified` needs a placebo-calibrated interval above zero and a Guideline 14 baseline |
| [0021](0021-federated-privacy-secagg-default-dp-measured.md) | Federated privacy: secure aggregation, measured DP | accepted | Masked updates by default, the server sees only the sum; DP-FedAvg measured with an exact accountant, not the default |
| [0022](0022-content-fingerprints-and-make-reproduce.md) | Content fingerprints and `make reproduce` | accepted, partly built | A digest of the graph, not the file; the portfolio has no line yet |
| [0023](0023-observability-json-logs-and-query-trace.md) | JSON logs and one trace per query | accepted, partly built | Named events and a `QueryTrace` per catalogue query, never in a digest |
| [0024](0024-evaluation-by-code-graders-and-replays.md) | Evaluation by code graders and replays | accepted, partly built | Every session replays in CI with no key; the eval has no score gates |
| [0025](0025-madr-4-with-confirmation.md) | MADR 4 with a Confirmation section | accepted | Each record names the test that keeps it true |
| [0026](0026-hybrid-search-in-one-cypher-statement.md) | Hybrid search in one Cypher statement | accepted | Full-text, vector and notes fused by reciprocal rank inside Relate |
| [0027](0027-memory-provenance-as-relationships.md) | Memory provenance as relationships | accepted | A note links `FROM` the ledger event that wrote it and `CLOSED_BY` the one that closed it |
| [0028](0028-audit-pack-json-codec-clone.md) | The audit pack is a json-codec clone | accepted | A deterministic tar anyone can check with `tar`, `shasum` and `jq` |
| [0029](0029-lazy-command-groups.md) | Command groups load when used | accepted | `barid -h` imports no stage and no analytics library |
| [0030](0030-consent-before-a-paid-call.md) | Consent before a paid call | accepted, partly built | A paid call shows its cost; no terminal and no `--yes` means no call |
