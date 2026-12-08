# qa-doh-portfolio on Neo4j Aura

**Ran: Aura.** Pushed with `relate push`, read back with `relate pull`: equal.

- When: 2026-12-08T17:31:50Z (UTC), 21.8 s, attempts: 1
- Relate CLI 1.4.0, relate-db 1.4.0, Barid 0.1.0
- Store: `stores/qa-doh-portfolio.rl` (0.18 MB), fingerprint `sha256:0cece8024dd9b11c7d3a48ed59cbf5604d60e857526bde2e83a4b221a702c57c`
- 118 nodes, 378 relationships; nothing below building level
- Push: 4 created, 492 updated (there from an earlier push), 0 skipped, nothing deleted
- Read back: relate pull (read-only) of every pushed id through the same credentials; counts and fingerprint equal to the store

| Label | Nodes |
|---|---:|
| Building | 5 |
| Bundle | 1 |
| Cause | 8 |
| CoolingPlant | 2 |
| ETS | 5 |
| Event | 39 |
| Intervention | 3 |
| MeasuredOutcome | 3 |
| Month | 34 |
| Rule | 14 |
| Site | 2 |
| SiteStore | 2 |

| Relationship | Count |
|---|---:|
| ADDRESSES | 2 |
| AFFECTS | 54 |
| APPLIED_TO | 3 |
| DETAILED_IN | 2 |
| DIAGNOSES | 13 |
| DURING | 78 |
| FLAGGED_BY | 20 |
| LOCATED_AT | 5 |
| RUNS | 18 |
| SERVES_BUILDING | 5 |
| SUPPLIES_ETS | 5 |
| USED | 170 |
| VERIFIED_BY | 3 |
