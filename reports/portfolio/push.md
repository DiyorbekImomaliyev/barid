# qa-doh-portfolio on Neo4j Aura

**Ran: Aura.** Pushed with `relate push`, read back with `relate pull`: equal.

- When: 2026-12-06T20:41:46Z (UTC), 24.1 s, attempts: 1
- Relate CLI 1.4.0, relate-db 1.4.0, Barid 0.1.0
- Store: `stores/qa-doh-portfolio.rl` (0.17 MB), fingerprint `sha256:d7a9ed356004158ebfcb4969aac2d0e8822dde6bffb5f67864fbfc884f3bd65f`
- 116 nodes, 376 relationships; nothing below building level
- Push: 492 created, 0 updated (there from an earlier push), 0 skipped, nothing deleted
- Read back: relate pull (read-only) of every pushed id through the same credentials; counts and fingerprint equal to the store

| Label | Nodes |
|---|---:|
| Building | 5 |
| Bundle | 1 |
| Cause | 8 |
| CoolingPlant | 2 |
| ETS | 5 |
| Event | 39 |
| Intervention | 2 |
| MeasuredOutcome | 2 |
| Month | 34 |
| Rule | 14 |
| Site | 2 |
| SiteStore | 2 |

| Relationship | Count |
|---|---:|
| ADDRESSES | 2 |
| AFFECTS | 54 |
| APPLIED_TO | 2 |
| DETAILED_IN | 2 |
| DIAGNOSES | 13 |
| DURING | 78 |
| FLAGGED_BY | 20 |
| LOCATED_AT | 5 |
| RUNS | 18 |
| SERVES_BUILDING | 5 |
| SUPPLIES_ETS | 5 |
| USED | 170 |
| VERIFIED_BY | 2 |
