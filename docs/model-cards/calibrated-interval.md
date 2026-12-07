# Calibrated savings interval (split conformal on placebo units)

## Model details

- What it is: the interval around a measured saving. A saving is read in a later year than its baseline, and buildings shift between years (weather, use, operation), which Guideline 14's fractional savings uncertainty cannot see. The interval is calibrated instead on placebo units: a meter and a pair of years with no known fix, fitted on the first year and predicting the second, so the true saving is zero. Split conformal prediction on their signed cumulative errors gives the interval (Angelopoulos and Bates 2021).
- Code: `src/barid/mv/calibrate.py` (used by `src/barid/mv/campus.py`).
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: real (BDG2 chilled-water meters at three hot sites) and simulated (the twins' weather-swap placebo units). Twin figures are simulated.
- Licence: code under the repository `LICENSE`; BDG2 is `CC BY 4.0`.

## Intended use

Put an honest 90<!--=reports/mv/calibration/bdg2_calibration.json#level_pct:.0f--> % interval on a saving measured with the savings baseline, and say whether the interval excludes zero. The verdict `verified` needs a calibrated interval above zero and a baseline that meets Guideline 14. (`reports/mv/calibration/bdg2_calibration.json`)

**Not for:** a meter or site unlike its calibration units (the real-meter check below fails for one site); a saving smaller than the interval is wide; any claim of coverage for a building class the calibration units do not contain.

## Data

- Real: 213<!--=reports/mv/calibration/bdg2_calibration.json#coverage.pooled.units:d--> BDG2 chilled-water meters at Fox, Bull and Panther, frozen in `src/barid/data/manifests/bdg2_calibration_meters.csv`; fitted on 2016, predicting 2017 (`reports/mv/calibration/bdg2_calibration.json`).
- Simulated: 189<!--=reports/mv/calibration/placebo_calibration.json#units:d--> placebo units from the campus and hotel twins, each their 2025 calendar under ERA5 weather years 2016 to 2025 with no fix (`reports/mv/calibration/placebo_calibration.json`; weather from Open-Meteo, `CC BY 4.0`).

## Method

For placebo errors `e`, the interval of a saving fraction `f` over a predicted baseline `P` is `[(f - q_hi) P, (f - q_lo) P]`, with `q_lo` and `q_hi` the conformal quantiles of the errors of units of the subject's twin and meter role, scored over the subject's own window. A given level needs a minimum number of units (`min_units` in `src/barid/mv/calibrate.py`). Coverage is checked by leaving a group out: a site for real meters, a weather-year pair for the twins. (`reports/mv/calibration/bdg2_calibration.json`)

## Metrics

Target: 90<!--=reports/mv/calibration/bdg2_calibration.json#target.coverage_pct:.0f--> % coverage, within plus or minus 5<!--=reports/mv/calibration/bdg2_calibration.json#target.tolerance_pct:.0f--> points (`reports/mv/calibration/bdg2_calibration.json`).

| Check | Coverage | Binomial interval | Source |
|---|---:|---|---|
| Real meters, leave one site out, all meters | 82.2<!--=reports/mv/calibration/bdg2_calibration.json#coverage.pooled.coverage_pct:.1f--> % | 76.3<!--=reports/mv/calibration/bdg2_calibration.json#coverage.pooled.binomial_95_pct.0:.1f--> to 87.0<!--=reports/mv/calibration/bdg2_calibration.json#coverage.pooled.binomial_95_pct.1:.1f--> | `reports/mv/calibration/bdg2_calibration.json` |
| The baseline it beats: Guideline 14 interval, same meters | 23.5<!--=reports/mv/calibration/bdg2_calibration.json#coverage.g14_fsu.coverage_pct:.1f--> % | 17.9<!--=reports/mv/calibration/bdg2_calibration.json#coverage.g14_fsu.binomial_95_pct.0:.1f--> to 29.8<!--=reports/mv/calibration/bdg2_calibration.json#coverage.g14_fsu.binomial_95_pct.1:.1f--> | `reports/mv/calibration/bdg2_calibration.json` |
| Real meters whose baseline meets Guideline 14 (chosen after the headline was known, so not the headline) | 91.4<!--=reports/mv/calibration/bdg2_calibration.json#sensitivity.pooled.coverage_pct:.1f--> % | 83.8<!--=reports/mv/calibration/bdg2_calibration.json#sensitivity.pooled.binomial_95_pct.0:.1f--> to 96.2<!--=reports/mv/calibration/bdg2_calibration.json#sensitivity.pooled.binomial_95_pct.1:.1f--> | `reports/mv/calibration/bdg2_calibration.json` |
| Twins, leave one weather pair out, whole-year window | 93.8<!--=reports/mv/calibration/placebo_calibration.json#windows[key=every hour, every day].pooled.coverage_pct:.1f--> % | 88.9<!--=reports/mv/calibration/placebo_calibration.json#windows[key=every hour, every day].pooled.binomial_95_pct.0:.1f--> to 97.0<!--=reports/mv/calibration/placebo_calibration.json#windows[key=every hour, every day].pooled.binomial_95_pct.1:.1f--> | `reports/mv/calibration/placebo_calibration.json` |

On real meters the interval does **not** meet its target: all-meter coverage is below the band, and the Guideline 14 interval covers fewer than a quarter of them. On the simulated twins it does meet it, which says the method works when the calibration units resemble the subject, not that it transfers.

Campus fix I1 (simulated): saved 42,049<!--=reports/mv/campus_I1.json#outcome.saved_kwh_elec:,.0f--> kWh of plant electricity, 90<!--=reports/mv/calibration/bdg2_calibration.json#level_pct:.0f--> % interval 41,344<!--=reports/mv/campus_I1.json#outcome.ci_low_cal_elec:,.0f--> to 44,813<!--=reports/mv/campus_I1.json#outcome.ci_high_cal_elec:,.0f--> kWh (`reports/mv/campus_I1.json`). In thermal energy the interval is 161,554<!--=reports/mv/campus_I1.json#outcome.ci_low_cal:,.0f--> to 175,114<!--=reports/mv/campus_I1.json#outcome.ci_high_cal:,.0f--> kWh_th and the twin's true saving is 167,386<!--=reports/mv/campus_I1.json#true_saved_kwh:,.0f--> kWh_th, inside it (`reports/mv/campus_I1.json`). (`reports/mv/calibration/bdg2_calibration.json`)

## Slices

Coverage by site on real meters: Bull 95.8<!--=reports/mv/calibration/bdg2_calibration.json#coverage.by_site.Bull.coverage_pct:.1f--> %, Fox 69.1<!--=reports/mv/calibration/bdg2_calibration.json#coverage.by_site.Fox.coverage_pct:.1f--> %, Panther 81.0<!--=reports/mv/calibration/bdg2_calibration.json#coverage.by_site.Panther.coverage_pct:.1f--> % (`reports/mv/calibration/bdg2_calibration.json`). By building type and by day-type window: `reports/ml/slices.md`. No window isolates Ramadan or weekends alone, so no Ramadan-only cut exists.

## Failure cases

- Coverage swings across sites (Fox is the low one above): an interval calibrated on two sites does not carry to a third whose weather year or use differs.
- The twin units share one calendar and one seed across weather years, so their errors are less varied than real buildings' (`reports/twin/placebo.md`).
- The recovery test (an injected saving) checks sign, window and units and draws a power curve; for this estimator the error does not depend on the injected saving, so it is never extra evidence of coverage (`reports/mv/calibration/bdg2_calibration.json`).

## Privacy

No personal data; real meters are BDG2's anonymised public release, twins are fictional.

## Leakage checks

`tests/test_leakage.py`: a group's interval does not move when only that group's own errors change; the committed reports leave their group out (`reports/ml/leakage.md`). One overlap is checked, not hidden: the campus fix I1 reports on the weather pair 2024 then 2025, and the twins' placebo units include that pair, which a real measurement can never have. A fix's interval is therefore calibrated without its own pair. For I1 the report `reports/ml/leakage.json` gives the low end of the stored interval, 161,554<!--=reports/ml/leakage.json#own_pair_sensitivity.0.stored_interval_kwh.0:,.0f-->, the low end computed without the pair, 161,554<!--=reports/ml/leakage.json#own_pair_sensitivity.0.interval_without_own_pair_kwh.0:,.0f-->, and the low end computed with it, 162,052<!--=reports/ml/leakage.json#own_pair_sensitivity.0.interval_kwh.0:,.0f--> kWh_th, from 56<!--=reports/ml/leakage.json#own_pair_sensitivity.0.units_the_stored_interval_used:d--> of 63<!--=reports/ml/leakage.json#own_pair_sensitivity.0.units_in_calibration:d--> units (`reports/ml/leakage.json`). The check `calibration-own-pair` in `reports/ml/leakage.md` passes only when the stored interval equals the one without the pair.

## Reproduce

```
uv run barid mv calibrate
uv run barid twin placebo && uv run barid mv placebo
uv run python -m barid.stats.report
uv run pytest tests/test_leakage.py tests/mv/test_calibrate.py
```
