# Reports

Every result Barid claims, written by a command and committed. Each report is Markdown for
reading, with JSON beside it for tests and the app, and SVG or CSV where a chart or a series
helps. The campus and the hotel are simulated twins: their savings show the method, not a Doha
result. [docs/evaluation.md](../docs/evaluation.md) gives each protocol.

| Folder | What it holds | Start with |
|---|---|---|
| [`fdd/`](fdd/) | The fault rules on labelled real data and on the twins' planted faults | [lbnl_eval.md](fdd/lbnl_eval.md), [campus_scenarios.md](fdd/campus_scenarios.md) |
| [`mv/`](mv/) | Measurement and verification of each fix (I1, I2, I3), baseline quality on real meters, interval calibration | [campus_I1.md](mv/campus_I1.md), [hotel_I3.md](mv/hotel_I3.md) |
| [`agent/`](agent/) | The agent's evaluation: replays, catalogue compliance, recall, precision | [eval.md](agent/eval.md) |
| [`relate/`](relate/) | How Relate runs every catalogue query (plans, db hits) and how the queries scale | [query-plans.md](relate/query-plans.md), [scaling.md](relate/scaling.md) |
| [`ml/`](ml/) | The learned parts: the card estimate, leakage checks, Ramadan and slice results | [fault_cost.md](ml/fault_cost.md) |
| [`fl/`](fl/) | Federated forecasting across seven buildings, with secure aggregation | [results.md](fl/results.md), [privacy.md](fl/privacy.md) |
| [`twin/`](twin/) | How the twins are calibrated, their ground truth, and Brick model coverage | [brick_coverage.md](twin/brick_coverage.md) |
| [`whatif/`](whatif/) | The twin previews of each fix across weather years | [whatif.md](whatif/whatif.md) |
| [`portfolio/`](portfolio/) | The portfolio push to Neo4j Aura and its read-back | [push.md](portfolio/push.md) |
