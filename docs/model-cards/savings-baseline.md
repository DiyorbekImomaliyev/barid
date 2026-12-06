# Savings baseline: time-of-week-and-temperature (TOWT)

## Model details

- What it is: a per-meter regression of hourly energy on the hour of the week and on outdoor temperature (after LBNL, Mathieu et al. 2011), with a modal variant (one TOWT per operating mode: term, break, Ramadan, closed) and an optional humidity term. Savings are the baseline's prediction for the reporting period minus the metered energy, with the ASHRAE Guideline 14 fractional savings uncertainty. It is fitted by least squares on one meter at a time; nothing is learned across buildings.
- Code: `src/barid/mv/towt.py`, `src/barid/mv/savings.py`; the candidate baselines are frozen in `src/barid/mv/plan.py`.
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: real (BDG2 chilled-water meters, United States) and simulated (the QA-DOH campus twin in Doha). Every campus figure below is simulated and shows that the method works, not what a real Doha building would save.
- Licence: code under the repository `LICENSE`; BDG2 is `CC BY 4.0`.

## Intended use

Estimate what a planned fix avoided on one meter, in kWh, from a baseline period before the fix and the weather of the reporting period. Use it only when the baseline meets the Guideline 14 hourly limits and the interval is the calibrated one (see the card for the calibrated interval).

**Not for:** day-ahead forecasting; ranking buildings; a saving claim from a meter whose baseline fails the limits; a Gulf saving claim from United States data.

## Data

- Real: 495<!--=reports/mv/bdg2_baseline_quality.json#overall.meters:d--> BDG2 chilled-water meters (`reports/mv/bdg2_baseline_quality.json`), of which 213<!--=reports/mv/bdg2_baseline_quality.json#hot_sites.meters:d--> at the three hot sites (Fox, Bull, Panther). Fitted on 2016, scored on 2017 with each site's own weather. Source: Miller et al. 2020, `doi:10.1038/s41597-020-00712-x`.
- Simulated: the QA-DOH campus twin, interventions I1 and I2, baseline then reporting windows in `reports/mv/campus_I1.json` and `reports/mv/campus_I2.json`.

## Method

1. Each hour of the week gets its own intercept; occupied hours get a piecewise-linear temperature response, unoccupied hours one slope.
2. Candidates are fixed in code before any reporting number is computed: time-of-week, calendar-aware (one TOWT per operating mode) and calendar-aware with outdoor humidity. The one with the lowest baseline CV(RMSE) is used, chosen on baseline data only.
3. Predictions are floored at zero and the coefficients are fitted on the floored predictions.
4. The savings interval is Guideline 14 Annex B; the headline interval is the placebo-calibrated one.

## Metrics

On real meters (no fix is known, so a baseline that fits should predict the next year within the Guideline 14 hourly limits of 30<!--=reports/mv/bdg2_baseline_quality.json#thresholds.cv_rmse_pct:.0f--> % CV(RMSE) and 10<!--=reports/mv/bdg2_baseline_quality.json#thresholds.abs_nmbe_pct:.0f--> % NMBE (`reports/mv/bdg2_baseline_quality.json`):

| Result | Value | Interval | Source |
|---|---:|---|---|
| Meters passing in-sample on 2016 | 23.4<!--=reports/mv/bdg2_baseline_quality.json#overall.fit_meets_g14_pct:.1f--> % | | `reports/mv/bdg2_baseline_quality.json` |
| Meters passing on the year after the fit (2017), all sites | 18.4<!--=reports/mv/bdg2_baseline_quality.json#overall.test_meets_g14_pct:.1f--> % | exact: 15.1<!--=reports/ml/slices.json#rows[model~savings baseline&slice=all sites&metric~share meeting].low:.1f--> to 22.1<!--=reports/ml/slices.json#rows[model~savings baseline&slice=all sites&metric~share meeting].high:.1f--> | `reports/mv/bdg2_baseline_quality.json`, `reports/ml/slices.json` |
| The same at the hot sites | 36.6<!--=reports/mv/bdg2_baseline_quality.json#hot_sites.test_meets_g14_pct:.1f--> % | exact: 30.1<!--=reports/ml/slices.json#rows[model~savings baseline&slice~hot sites&metric~share meeting].low:.1f--> to 43.5<!--=reports/ml/slices.json#rows[model~savings baseline&slice~hot sites&metric~share meeting].high:.1f--> | `reports/mv/bdg2_baseline_quality.json`, `reports/ml/slices.json` |
| Median CV(RMSE) on 2017, all sites | 47.6<!--=reports/mv/bdg2_baseline_quality.json#overall.test_cv_rmse_median:.1f--> % | bootstrap: 44.9<!--=reports/ml/slices.json#rows[model~savings baseline&slice=all sites&metric~median CV].low:.1f--> to 50.9<!--=reports/ml/slices.json#rows[model~savings baseline&slice=all sites&metric~median CV].high:.1f--> | `reports/mv/bdg2_baseline_quality.json`, `reports/ml/slices.json` |

On the simulated campus, the three candidates for intervention I1 against the twin's true saving. Time-of-week alone under-reads the saving, the calendar alone over-reads it, and the humidity term brings the estimate close (the twin is simulated, so the truth is known):

| Candidate | Baseline CV(RMSE) | Error against the true saving | Source |
|---|---:|---:|---|
| Time-of-week | 84.0<!--=reports/mv/campus_I1.json#candidates.Time-of-week TOWT.cv_rmse:.1f--> % | -27.5<!--=reports/mv/campus_I1.json#candidates.Time-of-week TOWT.error_vs_truth_pct:.1f--> % | `reports/mv/campus_I1.json` |
| Calendar-aware | 38.5<!--=reports/mv/campus_I1.json#candidates.Calendar-aware TOWT.cv_rmse:.1f--> % | 30.3<!--=reports/mv/campus_I1.json#candidates.Calendar-aware TOWT.error_vs_truth_pct:.1f--> % | `reports/mv/campus_I1.json` |
| Calendar-aware with humidity (selected) | 25.1<!--=reports/mv/campus_I1.json#candidates.Calendar-aware TOWT + humidity.cv_rmse:.1f--> % | -1.8<!--=reports/mv/campus_I1.json#candidates.Calendar-aware TOWT + humidity.error_vs_truth_pct:.1f--> % | `reports/mv/campus_I1.json` |

I1 saved 42,049<!--=reports/mv/campus_I1.json#outcome.saved_kwh_elec:,.0f--> kWh of plant electricity (simulated; `reports/mv/campus_I1.json`); the thermal saving is in the same report.

## Slices

Full table with counts and intervals: `reports/ml/slices.md`. By building type on real meters, the share passing on the year after the fit is 12.8<!--=reports/ml/slices.json#rows[model~savings baseline&slice=office&metric~share meeting].value:.1f--> % for offices and 30.2<!--=reports/ml/slices.json#rows[model~savings baseline&slice=lodging&metric~share meeting].value:.1f--> % for lodging (`reports/ml/slices.json`). Intervals are exact (Clopper-Pearson) for shares and bootstrap for medians, at level 0.95<!--=src/barid/stats/report.py#LEVEL:.2f--> (`src/barid/stats/report.py`). A slice with too few meters is marked small there, not hidden. The committed reports score one whole year per meter, so no season or day-type cut exists for this model.

## Failure cases

- Most real meters fail the limits on the year after the fit: 404<!--=reports/mv/bdg2_baseline_quality.json#test_failure_causes.failed:d--> meters fail, 223<!--=reports/mv/bdg2_baseline_quality.json#test_failure_causes.both:d--> of them on both CV(RMSE) and NMBE (`reports/mv/bdg2_baseline_quality.json`). Hour-to-hour scatter that a schedule-and-temperature model cannot explain is the main cause.
- A year-to-year shift (a drier year, a change of use) is invisible to the fit; the calibrated interval exists to widen for it.
- An hour of the week never seen in the baseline gets no prediction and is left out of the sum, not guessed.
- The model has no occupancy or process input; a plant whose load follows production, not weather and schedule, will fail the limits.

## Privacy

No personal data. BDG2 is published anonymised; the twin is fictional. The model is fitted locally on one meter and nothing leaves the building.

## Leakage checks

`tests/test_leakage.py`: the baseline does not move when the reporting load changes; a prediction does not read a later hour's weather; features come from weather streams, never from the meter; the fit and reporting periods are in time order and a baseline fitted on its own reporting period is refused; the campus baselines end before their reporting windows start (`reports/ml/leakage.md`). Each guard also fails on a planted leak.

## Reproduce

```
uv run barid mv bdg2-quality
uv run barid stores build qa-doh-campus
uv run python -m barid.stats.report
uv run pytest tests/test_leakage.py tests/mv
```
