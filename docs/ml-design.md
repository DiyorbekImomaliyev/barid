# ML design

This page is for a data scientist or reviewer who wants to know which problems Barid solves with rules and which with models, how each is split and checked for leakage, and how far its figures can be trusted.

Each model has a card in [model-cards/](model-cards/README.md) with its data, metrics and limits;
this page does not repeat them. The campus and the hotel are simulated twins driven by real
weather: every figure from them is a simulated figure.

## Rules or a model, baseline first

| Problem | Approach | What it must beat | Code | Card |
|---|---|---|---|---|
| A unit is faulty | Rules, not a model: APAR and NISTIR 7365 thresholds, fixed before any score; nothing fitted ([`PROVENANCE.md`](../queries/rules/PROVENANCE.md)) | Scored on labelled data, not against a model | [`fdd/`](../src/barid/fdd/) | none |
| What a fault costs | Screening estimate: the flagged hours against the same hours over the 28 days before | The simulated impact of the same fault | [`fdd/estimate.py`](../src/barid/fdd/estimate.py) | [fault-cost estimate](model-cards/fault-cost-estimate.md) |
| Energy nobody can explain | Calendar-aware TOWT, an adaptive conformal band and CUSUM | A same-weekday rolling z-score | [`mv/anomaly.py`](../src/barid/mv/anomaly.py) | [unexplained energy](model-cards/unexplained-energy.md) |
| What a fix saved | TOWT candidates, the lowest baseline-year CV(RMSE) recorded | LBNL's published TOWT | [`mv/plan.py`](../src/barid/mv/plan.py) | [savings baseline](model-cards/savings-baseline.md) |
| How sure the saving is | Split conformal interval on placebo units | ASHRAE Guideline 14 FSU | [`mv/calibrate.py`](../src/barid/mv/calibrate.py) | [calibrated interval](model-cards/calibrated-interval.md) |
| Day-ahead cooling across owners | Federated MLP: FedAvg, FedProx, clustered, fine-tuned | Local and pooled LightGBM and MLP | [`federated/`](../src/barid/federated/) | [federated forecast](model-cards/federated-forecast.md) |
| Days that look alike | 24-value day-shape vectors in a vector index | none: a descriptor | [`schema/`](../src/barid/schema/) | [day-shape vectors](model-cards/day-shape-vectors.md) |
| Words a person types | Hash-384 vectors fused with full text ([ADR 0026](adr/0026-hybrid-search-in-one-cypher-statement.md)) | Full text alone | [`agent/search.py`](../src/barid/agent/search.py) | [search vectors](model-cards/search-vectors.md) |

A rule is the baseline for fault detection because a facility manager can read it and a
standard publishes it. On the LBNL single-duct AHU (simulated by its publishers) the rules raised
0 false alarms in 303 fault-free days ([`lbnl_eval.md`](../reports/fdd/lbnl_eval.md)). On the
twins they found 9 of 9 planted campus faults and 8 of 8 planted hotel faults
([`campus_scenarios.md`](../reports/fdd/campus_scenarios.md),
[`hotel_scenarios.md`](../reports/fdd/hotel_scenarios.md)); precision there is in the reports
and is low for some rules.

## Time-ordered splits and leakage

| Model | Fit on | Scored on | Source |
|---|---|---|---|
| Placebo units | One year | The next year: 387 unit-window rows, each fit year + 1 = scored year | [`leakage.md`](../reports/ml/leakage.md) |
| Campus fixes I1 and I2 | The year before | From the day after the baseline ends | [`leakage.md`](../reports/ml/leakage.md) |
| Real-meter interval | Placebo errors of two hot BDG2 sites, each fit on 2016 and scored on 2017 | The third site's meters | [`bdg2_calibration.md`](../reports/mv/calibration/bdg2_calibration.md) |
| Federated forecast | 2016 | 2017; the cold-start split serves a client with no load history | [`results.md`](../reports/fl/results.md) |
| Anomaly comparator | Threshold chosen on 2024-09-03 to 2025-03-31 | 2025-04-01 to 2026-10-31, unread when choosing | [`anomaly_comparator.md`](../reports/ml/anomaly_comparator.md) |

`tests/test_leakage.py` holds 21 tests; each guard also has a planted leak that must fail.
`tests/mv/test_calibrate.py::test_every_fit_hour_is_earlier_than_every_scored_hour` holds the time
order of a placebo unit.

**One check fails in the committed report.** A fix's interval must not be calibrated on placebo
units of its own weather years, which a real measurement never has. The code now leaves them out
(`tests/test_leakage.py::test_twin_bounds_leave_the_subjects_own_pair_out`), but the committed I1
interval was built before that and used 7 such units of 63. Without them the interval is 161,554
to 175,113 kWh_th, against 162,052 to 175,113 stored; the simulated truth, 167,386, is inside both
([`leakage.md`](../reports/ml/leakage.md)). `uv run barid stores build qa-doh-campus` re-verifies
I1, and `uv run python -m barid.stats.report` rewrites the table.

## Results by slice

[`slices.md`](../reports/ml/slices.md) cuts every committed result by site, building type, season
and day type, marks slices under 30 units as small, and lists the cuts the reports cannot make.

| Model | Slice | Result | Source |
|---|---|---|---|
| TOWT baseline, real BDG2 chilled-water meters | All 495 meters | 18.4 % meet Guideline 14 on the year after the fit | [`slices.md`](../reports/ml/slices.md) |
| | 213 meters at the hot sites | 36.6 % | |
| Unexplained energy, simulated campus | All 4,174 fault-free meter-days | 6.0 % false-alarm days | [`slices.md`](../reports/ml/slices.md) |
| | Ramadan, 240 meter-days | 4.6 % | |
| | Winter, 968 meter-days | 12.8 % | |
| Unexplained energy against the z-score, simulated | 6 planted faults | Detector 3 of 6 at 6.0 % false-alarm days; z-score 6 of 6 at 16.2 % | [`anomaly_comparator.md`](../reports/ml/anomaly_comparator.md) |
| Fault-cost estimate, simulated hotel | 3 cases | Mean absolute error 74.1 %; one case estimated at zero | [`fault_cost.md`](../reports/ml/fault_cost.md) |

The detector trades detection for fewer false alarms: the plain comparator finds more planted
faults but raises 10.2 percentage points more false-alarm days (6.5 to 13.9). Three cases cannot
validate the fault-cost estimate; its card calls it a screening estimate.

**Ramadan on real meters.** The twins assume a Ramadan day shape. Three real feeders of Tetouan,
Morocco (D009, 2017) show night load at 1.41 to 1.45 times the weeks before and morning load at
0.88 to 0.92 ([`ramadan.md`](../reports/ml/ramadan.md)). A city feeder is not a campus: the
report finds nothing that confirms the twins and nothing that requires changing them.

## Calibrated savings

A saving is verified only when its calibrated interval is above zero and its baseline meets
Guideline 14 ([ADR 0020](adr/0020-calibrated-savings-intervals.md)). The campus fixes, simulated:

| | I1 on `LH-AHU-2-M-CHW` | I2 on `LH-M-CHW` |
|---|---|---|
| Saved, kWh_th | 164,310 | 21,572 |
| Calibrated 90 % interval, kWh_th | 162,052 to 175,113 | 17,669 to 25,813 |
| True saving (simulated), kWh_th | 167,386, inside | 22,500, inside |
| Verdict | `verified` | `verified` |
| Same saving, interval from real meters | 43,601 to 320,847 | -5,359 to 56,495, includes zero |

Sources: [`campus_I1.md`](../reports/mv/campus_I1.md), [`campus_I2.md`](../reports/mv/campus_I2.md).
The baseline recorded for both is calendar-aware TOWT with humidity. The candidate list was not
fixed blind: the humidity candidate was added after the dry-bulb candidates overstated the
simulated I1 saving, as the report says. The plain TOWT's baseline-year CV(RMSE) was 84.0 %
on I1 and 74.1 % on I2.

| Calibration set | Coverage of the 90 % interval | Target | Source |
|---|---|---|---|
| Twins' placebo units, pooled (simulated) | 93.8 % of 162 | 85 to 95 % | [`placebo_calibration.md`](../reports/mv/calibration/placebo_calibration.md) |
| 213 real BDG2 meters, one site held out | 82.2 %, below the band | 85 to 95 % | [`bdg2_calibration.md`](../reports/mv/calibration/bdg2_calibration.md) |

The twins' intervals are narrow because the twins share one simulator. The real-meter row is the
honest scale for a real building, and it is wider.

**The hotel's fix, I3 (a pool cover), is measured by the same method** on the pool hall unit's
meter, calibrated on the hotel's air-unit placebo units. No report of it is committed yet:
`uv run barid stores build qa-doh-hotel` writes and verifies it, then
`uv run barid mv verify --intervention I3` prints it.

## Simulated and measured

| Source | Real or simulated | Used for |
|---|---|---|
| ERA5 weather for Doha | Real | Driving both twins |
| Campus and hotel twins | Simulated | Rules, anomalies, savings, the agent, the demo |
| BDG2 chilled-water meters, 2016 and 2017 | Real | Baseline quality, the real-meter interval, the federated forecast |
| LBNL FDD single-duct AHU | Simulated by its publishers | Rule false alarms and per-class scores |
| Tetouan feeders, 2017 | Real | Ramadan day shape only |

No figure on any page is a metered saving of a real building. A card says "measured" only from an
M&V outcome with the verdict `verified`, and every outcome must state whether it is `simulated`
([`outcome.py`](../src/barid/mv/outcome.py)).

## Federated learning and privacy

Seven BDG2 clients train a day-ahead forecaster; readings never leave a client store. Mean
CV(RMSE) over clients, 5 seeds, test year 2017 ([`results.md`](../reports/fl/results.md)):

| Method | CV(RMSE) % | What leaves each client |
|---|---:|---|
| Naive: same hour the day before | 34.8 | nothing (reads the building's own past load) |
| Local LightGBM | 38.3 ± 0.2 | nothing |
| FedAvg + fine-tune | 43.7 ± 0.6 | a masked update, sample count |
| Local MLP | 43.6 ± 0.4 | nothing |
| Pooled LightGBM | 46.7 ± 0.2 | every raw reading |
| Clustered FedAvg | 47.9 ± 0.2 | a masked update, sample count, signature |
| Naive: same hour a week earlier | 48.1 | nothing (reads the building's own past load) |
| FedAvg | 53.8 ± 0.7 | a masked update, sample count |

Local LightGBM is the best trained method, and repeating each meter's reading from the day before
beats every trained method; the models never read past load, so that they can serve a building
with no meter. Federation's case is that newcomer: leaving one site out at a time, FedAvg reaches
60.0 % against 61.9 % for a pooled MLP and 61.1 % for pooled LightGBM, and the nearest cluster's
model 56.8 %, without pooling anyone's data.

**Privacy as built** ([ADR 0021](adr/0021-federated-privacy-secagg-default-dp-measured.md)): every
round reaches the server through secure aggregation, so it sees only the sum of the clients'
updates, never one client's update, loss or update norm. It is simulated in one process: a
deployment adds key agreement, a cryptographic mask generator, dropout recovery and authenticated
channels ([`privacy.md`](../reports/fl/privacy.md)). Sample counts and the clustering signature
are sent in the clear, and the default model has no differential-privacy guarantee.

**Privacy measured:** client-level DP-FedAvg (clip C = 0.2817, Gaussian noise, an exact accountant)
over seeds 0 to 2, 100 rounds, ε for one whole client at δ = 1e-5
([`privacy.md`](../reports/fl/privacy.md)). FedAvg without DP scores 54.1 % on these seeds,
60.5 % on cold start; a constant forecast scores 77.8 %.

| Noise σ | ε at δ = 1e-5 | CV(RMSE) %, temporal | CV(RMSE) %, cold start | Secure aggregation |
|---|---:|---:|---:|---|
| 0 (clipping only) | none | 52.3 | 59.2 | on |
| 0.1 | 5,426 | 52.4 | 59.2 | on |
| 0.3 | 697 | 53.0 | 59.3 | on |
| 1.0 | 91.8 | 62.9 | 89.2 | on |
| 3.44 | 16 | 14,440 | 37,045 | on |
| 10.8 | 4 | 454,295 | 1,113,547 | on |
| 37.3 | 1 | 19,052,378 | 45,434,484 | on |

With seven clients, differential privacy that protects anyone leaves a model far worse than a
constant forecast; the cost stays under two points only at ε = 697 or weaker, which promises almost
nothing. DP is offered and measured, not on by default.

## Seeds

| What | Seed | Where |
|---|---|---|
| Federated runs | 0 to 4 | [`results.md`](../reports/fl/results.md) |
| Federated privacy study | 0 to 2; secure-aggregation masks from the operating system | [`privacy.md`](../reports/fl/privacy.md) |
| Twin noise | The scenario's `seed`, then per stream name | [`doha_campus.yaml`](../src/barid/twin/scenarios/doha_campus.yaml), [`doha_hotel.yaml`](../src/barid/twin/scenarios/doha_hotel.yaml) |
| Bootstrap intervals in the slice report | `SEED = 20250101` | [`stats/report.py`](../src/barid/stats/report.py) |

## Next

[AI design](ai-design.md): where the model judges, what it may call, and how its answers are checked.
