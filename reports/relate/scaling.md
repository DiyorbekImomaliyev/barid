# Scaling: one hotel tower to a hundred in one store

Written by `scripts/scaling.py`. Each tower is a full copy of the hotel twin's graph (23,232 nodes and 27,795 relationships) under its own ids, in one `:memory:` store that enforces Barid's graph type; each then takes the hotel's sample property-management feed through the `hotel-import` extension's own code. Every query runs with the plan table's parameters (`scripts/query_plans.py`) and is profiled with `PROFILE`; its time is the median of nine runs after two warm-ups. The data are simulated; db hits are exact for a store and a statement, milliseconds depend on the machine and on what else runs on it (Darwin arm64, Python 3.12.15).

## The store

| Towers | Nodes | Relationships | Load (s) | Feeds through hotel-import (s) |
|---:|---:|---:|---:|---:|
| 1 | 23,240 | 27,803 | 5.0 | 0.0 |
| 10 | 232,382 | 278,012 | 55.9 | 0.3 |
| 100 | 2,323,802 | 2,780,102 | 750.5 | 5.7 |

## Five queries

| Query | 1 tower: db hits | 10 towers: db hits | 100 towers: db hits | Db hits, 1 to 100 |
|---|---:|---:|---:|---:|
| `agent_affected` | 5,154 | 5,154 | 5,154 | flat |
| `web_today_path` | 1,038 | 1,038 | 1,038 | flat |
| `agent_search` | 441 | 439 | 479 | x1.1 |
| `fdd_blast_radius` | 8,197 | 81,970 | over the 256 MB value limit | - |
| `agent_campus_overview` | 7,965 | 79,650 | 796,500 | x100.0 |

Relate 1.4 counts no db hits for a `SHORTEST` expansion or a `SEARCH`, so for `agent_search` the count bounds only the lookups around its index searches; its time includes them.
