# Architecture decision records

Each record states a decision Barid made, the context that forced it and its consequences.

| ADR | Decision |
|---|---|
| [0001](0001-one-store-per-building.md) | One Relate store per building: the store boundary is the privacy boundary |
| [0002](0002-graph-for-context-parquet-for-series.md) | The graph holds context; raw time series stay in Parquet |
| [0003](0003-store-layout.md) | Directory stores for work, single-file bundles for distribution, JSONL for the browser |
| [0004](0004-brick-aligned-graph-type.md) | A Brick-aligned schema, enforced by Relate's graph type |
| [0005](0005-facts-to-code-judgments-to-the-model.md) | Facts go to code, judgments go to the model |
| [0006](0006-guarded-agent.md) | A guarded agent: read-only MCP, catalogue-only Cypher, replayable sessions |
| [0007](0007-hand-written-federated-averaging.md) | Hand-written federated averaging in numpy, with exact privacy claims |
| [0008](0008-licence-clean-committed-data.md) | Committed data comes only from redistributable sources |
