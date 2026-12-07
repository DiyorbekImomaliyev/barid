# Fault-cost screening estimate

## Model details

- What it is: a screening estimate of the chilled water a fault case cost, for equipment with its own chilled-water meter. It is the meter's use in the case's flagged hours less the median of the same local hours over the days before the case began; the quartile baselines give a range. Zone and guest-room cases use a floor-area share or a peer comparison instead (`src/barid/fdd/estimate.py`). It is a baseline of medians, not a regression.
- Code: `src/barid/fdd/estimate.py`.
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: simulated (the twins' planted faults). Labelled "screening estimate on simulated data" in every card it appears on.
- Licence: code under the repository `LICENSE`.

## Intended use

Give a person a first order of magnitude for a fault's cost, in kWh_th, so cases can be ranked. It is not a measurement; only M&V turns a saving into a measured one.

**Not for:** a measured saving, a bill, or a case whose weather differs a lot from the days before it (weather is not modelled).

## Data

Baseline window: the 28<!--=src/barid/fdd/estimate.py#BASELINE_DAYS:d--> days before the case's first day (`src/barid/fdd/estimate.py`). Only metered equipment gets a figure.

## Method

Per flagged hour, the meter's reading minus the median (and the first and third quartiles) of the same local hour over the window; summed, clamped at zero. No fitted parameters.

## Metrics

The hotel scenario report holds the estimate beside the twin's simulated impact for the faults that have a meter (`reports/fdd/hotel_scenarios.json`):

| Fault | Simulated impact (kWh_th) | Estimate (kWh_th) | Source |
|---|---:|---:|---|
| H3, ballroom schedule override | 120,431<!--=reports/fdd/hotel_scenarios.json#faults[id=H3].simulated_impact_kwh_th:,.0f--> | 135,456<!--=reports/fdd/hotel_scenarios.json#faults[id=H3].estimated_kwh_th:,.0f--> | `reports/fdd/hotel_scenarios.json` |
| H4, stuck heating valve | 32,651<!--=reports/fdd/hotel_scenarios.json#faults[id=H4].simulated_impact_kwh_th:,.0f--> | 68,549<!--=reports/fdd/hotel_scenarios.json#faults[id=H4].estimated_kwh_th:,.0f--> | `reports/fdd/hotel_scenarios.json` |
| H5, night air reduction lost | 10,147<!--=reports/fdd/hotel_scenarios.json#faults[id=H5].simulated_impact_kwh_th:,.0f--> | 0<!--=reports/fdd/hotel_scenarios.json#faults[id=H5].estimated_kwh_th:,.0f--> | `reports/fdd/hotel_scenarios.json` |

Error against the simulated impact, (estimate - impact) / impact, from `reports/ml/fault_cost.json` (n = 3<!--=reports/ml/fault_cost.json#n:d-->, one hotel):

| Fault | Signed error (%) | Absolute error (%) | Source |
|---|---:|---:|---|
| H3 | 12.5<!--=reports/ml/fault_cost.json#rows[case=H3].signed_error_pct:.1f--> | 12.5<!--=reports/ml/fault_cost.json#rows[case=H3].absolute_error_pct:.1f--> | `reports/ml/fault_cost.json` |
| H4 | 109.9<!--=reports/ml/fault_cost.json#rows[case=H4].signed_error_pct:.1f--> | 109.9<!--=reports/ml/fault_cost.json#rows[case=H4].absolute_error_pct:.1f--> | `reports/ml/fault_cost.json` |
| H5 | -100.0<!--=reports/ml/fault_cost.json#rows[case=H5].signed_error_pct:.1f--> | 100.0<!--=reports/ml/fault_cost.json#rows[case=H5].absolute_error_pct:.1f--> | `reports/ml/fault_cost.json` |

Overall (`reports/ml/fault_cost.json`): mean signed error 7.5<!--=reports/ml/fault_cost.json#overall.mean_signed_error_pct:.1f--> %, mean absolute error 74.1<!--=reports/ml/fault_cost.json#overall.mean_absolute_error_pct:.1f--> %. No interval is given: three cases are three cases, and they share one hotel. The campus has no estimates. No simpler comparator was run.

## Slices

Not reported: the committed reports hold only the three metered hotel faults above.

## Failure cases

- H4: the estimate is about double the simulated impact; the days before the case were not weather-matched.
- H5: the estimate is zero where the simulated impact is not.
- Guest-room faults have no meter on the room, so a share of a riser meter would mislead; they get an engineering estimate instead.

## Privacy

No personal data.

## Leakage checks

`tests/test_leakage.py`: readings after the case's first day, outside its flagged hours, cannot change the estimate; readings in the window before it do (so the test is not vacuous); a baseline filled from later readings trips the guard.

## Reproduce

```
uv run barid fdd hotel
uv run python -m barid.stats.report
uv run pytest tests/test_leakage.py tests/fdd/test_estimate.py
```
