# Evaluation

Every figure here comes from a committed report under [`reports/`](../reports/), written by
the command named in its section. Each report states its data, protocol and limits; this page
summarises them. Data labelled *simulated* demonstrates a method and is not a measured result.

| Area | Data | Command | Report |
|---|---|---|---|
| Fault rules, labelled faults | LBNL SDAHU (simulated) | `barid fdd evaluate` | [reports/fdd/lbnl_eval.md](../reports/fdd/lbnl_eval.md) |
| Fault rules, planted faults | QA-DOH campus to 2025-12-31 (simulated) | `barid fdd campus` | [reports/fdd/campus_scenarios.md](../reports/fdd/campus_scenarios.md) |
| M&V of interventions I1 and I2 | QA-DOH campus to 2026-10-31 (simulated) | `barid stores build qa-doh-campus` (runs `barid mv verify`) | [campus_I1.md](../reports/mv/campus_I1.md), [campus_I2.md](../reports/mv/campus_I2.md) |
| Baseline quality | BDG2 v1.0 (metered, US) | `barid mv bdg2-quality` | [reports/mv/bdg2_baseline_quality.md](../reports/mv/bdg2_baseline_quality.md) |
| Federated forecasting | BDG2 v1.0 (metered, US) | `barid federated run` | [reports/fl/results.md](../reports/fl/results.md) |
| Campus ground truth and calibration | QA-DOH campus (simulated) | `barid stores build qa-doh-campus` | [campus_ground_truth.md](../reports/twin/campus_ground_truth.md), [campus_calibration.md](../reports/twin/campus_calibration.md) |
| Brick mapping coverage | Mortar, BTS, LBNL models | `barid fdd brick-coverage` | [reports/twin/brick_coverage.md](../reports/twin/brick_coverage.md) |
| The agent | QA-DOH campus (simulated) | `barid agent eval` | [reports/agent/eval.md](../reports/agent/eval.md) |

## Fault detection

**Thresholds are fixed before scoring.** The rules use the published APAR parameters
(NISTIR 7365 Table 4.1: temperature tolerance 2.0 °C, valve and damper tolerance 0.02,
outdoor-air fraction tolerance 0.3, 90 min start-up and 60 min mode-switch delays) and a 60
min persistence, all set in `src/barid/fdd/config.py`. Nothing was fitted to either
evaluation.

### LBNL single-duct AHU

One simulated AHU serving five zones, one-minute samples for a year, each fault present all
year. The unit is an operating day (fan on for at least 60 minutes).

* **False alarms: 0 of 303 fault-free operating days.**
* Per fault class, over the operating days of all files:

  | Fault class | Precision | Recall | F1 |
  |---|---:|---:|---:|
  | Cooling valve stuck | 1.00 | 0.81 | 0.89 |
  | Cooling valve leak | 0.72 | 0.49 | 0.58 |
  | Outdoor-air damper stuck | 1.00 | 1.00 | 1.00 |
  | Supply-air temperature sensor bias | 1.00 | 0.43 | 0.60 |

* **Seasonal observability.** The sensor bias and the leak are found on 43 % and 49 % of days
  over the year, but on 1 % of summer days: both need the cooling coil commanded shut, and in
  summer it almost never is. A building in Doha runs like that summer for most of the year
  (see [data.md](data.md)).
* **Basic points only.** Re-run on a graph with only the points a typical building automation
  system exposes, the actuator-feedback rules have nothing to bind to and drop out, with no
  change to any rule.
* The outdoor-air temperature bias files are excluded: they are byte-identical to each other
  and their logged temperature matches the fault-free run.

### Planted faults on the campus twin

Five faults planted in the simulated campus, scored per entity-day (one AHU, ETS or zone on
one local day) over two years. A fault's precision counts every alarm its rules raised
anywhere on the campus.

* **5 of 5 planted faults detected.**

  | Fault | What was planted | Rule | Precision | Recall |
  |---|---|---|---:|---:|
  | S1 | Unscheduled classrooms held at 21 °C | all S1 rules | 0.40 | 1.00 |
  | S2 | AHU cannot meet its supply-air setpoint (fouled coil) | `ahu_sat_high_cooling_saturated` | 0.83 | 0.31 |
  | S3 | AHU runs through the Friday-Saturday weekend | `ahu_cooling_on_weekend` | 1.00 | 1.00 |
  | S4 | Low chilled-water delta-T at an ETS | `ets_low_delta_t` | 1.00 | 1.00 |
  | S5 | Schedule not switched to Ramadan hours | `ahu_cooling_ramadan_offhours` | 1.00 | 0.90 |

* **S1's precision** is low because 96 % of the two zone rules' false entity-days fall in
  December to February, when Doha zones sit below their cooling setpoint without any fault.
  The report explains the fix (read the live zone setpoint) and why it was not made: it would
  be fitted to this result.
* **S2's recall** is low because the weakened coil still met its setpoint on most active days;
  the twin's own evidence for the fault holds on 11 of 32 active days, and the rule alarmed on
  10 of them.
* The calendar rules read each unit's `OperatingSchedule` from the graph. The report
  compares them with and without schedules.

## Measurement and verification

### Intervention I1 on the campus

I1 put the unscheduled classrooms of two Lecture Hall zones into standby from 12 January 2025. The
baseline is fitted to the year before and projected over the rest of 2025.

* Three candidate baselines are fitted to the baseline year, and the one with the lowest
  baseline CV(RMSE) is recorded, so the choice never sees the reporting period:

  | Baseline | Baseline CV(RMSE) | Avoided energy | Guideline 14 interval (90 %) |
  |---|---:|---:|---:|
  | Time-of-week TOWT (LBNL) | 84.0 % | 121,429 kWh_th | 84,182 to 158,676 |
  | Calendar-aware TOWT | 38.5 % | 218,124 kWh_th | 190,511 to 245,737 |
  | Calendar-aware TOWT + humidity (recorded) | 25.1 % | 164,310 kWh_th | 151,777 to 176,842 |

* **Verdict: `verified`.** The calibrated 90 % interval, 161,554 to 175,113 kWh_th, excludes
  zero, and the baseline meets Guideline 14 (CV(RMSE) 25.1 %, NMBE 0.59 %, fractional savings
  uncertainty 4.6 % at 68 %). The interval is calibrated on the twin's no-fix placebo units of
  the same meter role, each unit's own weather years left out (56 units).
* **Against the truth.** The twin's counterfactual run says the true saving is 167,386
  kWh_th. The estimate is 1.8 % low and the truth lies inside the interval.
* **What it is worth.** 42,049 kWh of plant electricity at 0.90 kW/TR (41,344 to 44,813) and
  19.4 t CO2 at 0.4606 kgCO2/kWh. These are simulated figures.
* **How far to trust it.** The humidity candidate was added after the dry-bulb candidates
  overstated the saving, so the candidate list saw the reporting period even though the
  selection rule did not. The report lists the alternatives and their errors.

### Baseline quality on real meters

The published TOWT model, fitted to 2016 and scored against Guideline 14's hourly limits on
495 BDG2 chilled-water meters:

* **116 of 495 (23.4 %) pass in-sample; 91 (18.4 %) pass on 2017.**
* At the three hot sites: 93 of 213 (43.7 %) and 78 (36.6 %).

A baseline is checked against the limits before a saving is reported from it, rather than
assumed fit.

## Federated forecasting

Hourly chilled-water load per meter on seven BDG2 clients, normalised by the meter's 2016
mean; train 2016, test 2017; features are the site's weather and calendar and the building's
use group and floor area, never past load. Five seeds; client score is the median over its
meters, method score the mean over clients.

| Method | CV(RMSE) % | abs NMBE % | What leaves each client |
|---|---:|---:|---|
| Naive: same hour the day before | 34.8 | 0.1 | nothing (reads the building's own past load) |
| Local LightGBM | 38.3 | 2.4 | nothing |
| Local MLP | 43.6 | 4.2 | nothing |
| FedAvg + fine-tune | 43.7 | 2.7 | a masked update, sample count |
| Clustered FedAvg + fine-tune | 43.9 | 2.6 | the same, plus the signature |
| Pooled LightGBM | 46.7 | 5.3 | every raw reading |
| Clustered FedAvg | 47.9 | 8.8 | a masked update, sample count, signature |
| Naive: same hour a week earlier | 48.1 | 0.3 | nothing (reads the building's own past load) |
| Pooled MLP | 49.8 | 6.2 | every raw reading |
| FedProx | 53.5 | 17.9 | a masked update, sample count |
| FedAvg | 53.8 | 18.3 | a masked update, sample count |

**Cold start** (each site in turn held out of the federation, both of its clients where it has two):

| Method | CV(RMSE) % |
|---|---:|
| Nearest cluster by signature | 56.8 |
| FedAvg | 60.0 |
| Pooled LightGBM | 61.1 |
| Pooled MLP | 61.9 |

What this shows:

* Local LightGBM is the best trained model. A shared model cannot beat each client's own.
* Repeating each meter's reading from the day before beats every trained model; the models never
  read past load, so that they can serve a building with no meter.
* FedAvg loses to pooling, and FedProx does not close the gap.
* Clustering clients by their graph signature narrows the gap; fine-tuning brings federated
  models level with local training and removes most of FedAvg's bias.
* For a newcomer with no history, FedAvg is on a par with pooled training, and the nearest
  cluster's model does better on average, without anyone pooling readings. That, with data
  locality, is what federation buys here.
* Updates reach the server through simulated secure aggregation, so it sees only their sum.
  Client-level differential privacy is offered and measured, not on by default: with seven clients,
  every setting calibrated to ε = 16, 4 or 1 leaves a model far worse than a constant forecast
  ([`privacy.md`](../reports/fl/privacy.md)).

Comparisons are tested per client with Diebold-Mariano tests (Harvey-Leybourne-Newbold
correction); the report gives the per-client results.

## Brick mapping coverage

Every Brick model available to Barid was mapped and imported under the enforced graph type:
45 of 45 Mortar models, 3 of 3 BTS models and 1 of 1 LBNL model. Known Brick or REC classes
cover 99.8 %, 97.7 % and 100 % of their entities. The report also counts, per dataset and
rule, how many AHUs a fault rule can bind to.

## The agent

`barid agent eval` replays each recorded session (one question per planted scenario, plus a
flagship question that spans all five and intervention I1) and scores the replayed Diagnosis
against the scenario file, with no model call:

| Metric | Meaning |
|---|---|
| Precision | Share of the entities the answer names that belong to the question's scenarios, their buildings or the site |
| Recall | Share of the core scenario's equipment, zones and interventions the answer names |
| Catalogue compliance | Share of the statements that reached the store that were catalogue entries (measured, not assumed) |
| First-try compliance | Share of the model's `read_cypher` attempts the guard let through |
| Evidence completeness | Share of findings backed by at least one query run of the session |
| Hallucinated-entity rate | Share of the distinct ids the answer cites that do not exist in the graph |

The questions are in [`src/barid/agent/questions.yaml`](../src/barid/agent/questions.yaml).
They are phrased as a facility manager would ask them, without naming the equipment or the
fault.

Results for the six questions, recorded with `claude-sonnet-5-5` on 8 December 2026 and
replayed each on the store it was recorded on ([reports/agent/eval.md](../reports/agent/eval.md)):

* All six sessions replay with every digest matching.
* Catalogue compliance and first-try compliance are both 100 %: the model never had a call
  denied.
* Evidence completeness is 100 % of 25 findings, and the hallucinated-entity rate is 0 %.
* Entity precision is 44 % and recall of core entities 72 % (96 % of the planted entities the
  store can observe through a point, a meter or a measured outcome).

| Question | Findings | Precision | Recall | Tool calls |
|---|---:|---:|---:|---:|
| s1 (S1, overcooled unscheduled classrooms) | 4 | 64 % | 60 % | 15 |
| s2 (S2, fouled coil) | 5 | 57 % | 100 % | 15 |
| s3 (S3, weekend operation) | 3 | 50 % | 100 % | 14 |
| s4 (S4, low delta-T at an ETS) | 5 | 12 % | 100 % | 15 |
| s5 (S5, Ramadan schedule) | 3 | 33 % | 25 % | 18 |
| flagship (the planted faults, and what to fix first) | 5 | 47 % | 50 % | 15 |

How to read it:

* **Precision is strict.** Any entity outside the question's scenarios counts against it, even
  one with a real, rule-detected fault. In s4 the answer names the faulty ETS and the air
  handler and zones downstream of it; only the ETS is planted, so precision is 12 %.
* **s5 recall** is low because the answer names the air handler but not the fan-coil units the
  scenario also covers.
* **Unobservable entities lower recall.** A VAV box that no point measures cannot be named from
  the graph; the observable recall column leaves those out.
* The six sessions averaged 15.3 tool calls and 46 seconds each, and cost USD 1.45 in total.
  The 12 other recorded sessions (three more on the campus, nine on the hotel) are checked by
  replay and by the acceptance checks of `barid agent accept`, not scored against planted
  truth.
