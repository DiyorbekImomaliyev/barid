---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0020: A saving's range is calibrated on placebo units; `verified` needs it above zero

## Context and problem statement

A measured saving is the meter's use against a baseline model's prediction. ASHRAE Guideline 14's
fractional savings uncertainty (FSU) counts only the scatter inside one year. A baseline also drifts
between years with weather, calendar and use, and FSU does not see that. A verdict of `verified` on
an FSU interval alone can call noise a saving.

## Considered options

1. FSU from ASHRAE Guideline 14 alone.
2. Split conformal intervals from placebo units: the same plan scored where nothing was fixed, so
   the true saving is zero, then the range of their errors.
3. A Bayesian baseline with a posterior interval.

## Decision outcome

Chosen option: 2, because it measures the between-year error directly and needs no distribution
assumption, only exchangeable units.

* A placebo unit fits a baseline on one year and scores the next, with no fix. Two sources
  ([`calibrate.py`](../../src/barid/mv/calibrate.py), [`twin/placebo.py`](../../src/barid/twin/placebo.py)):
  * 213 real meters from 3 hot sites of the Building Data Genome 2 (BDG2), fit on 2016 and scored
    on 2017, calibrated leaving one site out;
  * the twins' meters over nine weather-year pairs (simulated), one twin, meter role and window at
    a time.
* The interval is the conformal order statistics of the placebo errors at α = 0.10. Fewer than 19
  units give no interval, not a narrow one.
* A plan's interval leaves out the units of its own weather years: a no-fix run of the same years
  is something a real measurement can never have.
* `verified` needs the calibrated interval above zero **and** a baseline that meets Guideline 14
  (CV(RMSE) at most 30 %, |NMBE| at most 10 %), in
  [`outcome.py`](../../src/barid/mv/outcome.py). A calibrated interval wholly below zero on such a
  baseline is `increased`; anything else is `inconclusive`, with the reason. The FSU interval and
  the real-meter interval are reported beside it. Plans frozen before calibration keep the
  Guideline 14 rules, including `verified_not_g14_compliant`.
* The baseline is chosen by the lowest baseline-year CV(RMSE) among the plan's candidates, frozen
  before the reporting period is read.

### Consequences

* Good, because a verdict states how a no-fix year would have scattered, from evidence.
* Bad, because the twins' intervals are narrow: the twins share one simulator. The real-meter
  interval is wider and is printed beside them for scale.
* Bad, because on BDG2 the leave-one-site-out coverage is 82.2 % over 213 meters, below the 85 to
  95 % band ([`bdg2_calibration.md`](../../reports/mv/calibration/bdg2_calibration.md)). The report
  says so.

### Confirmation

* `tests/mv/test_calibrate.py::test_a_90_percent_interval_needs_19_units`,
  `tests/mv/test_calibrate.py::test_bounds_are_the_conformal_order_statistics` and
  `tests/mv/test_calibrate.py::test_a_group_never_calibrates_itself_and_its_own_shift_shows`
* `tests/mv/test_mv_savings_outcome.py::test_a_calibrated_verdict_needs_its_interval_above_zero_and_a_g14_baseline`
* `tests/mv/test_twin_calibration.py::test_a_held_out_pairs_units_never_calibrate_its_interval`
* `tests/test_leakage.py::test_twin_bounds_leave_the_subjects_own_pair_out` and
  `tests/test_leakage.py::test_every_caller_of_twin_bounds_passes_the_plans_pair`
* `tests/mv/test_calibrate.py::test_every_fit_hour_is_earlier_than_every_scored_hour`

## More information

[ML design: calibrated savings](../ml-design.md#calibrated-savings),
[model card](../model-cards/calibrated-interval.md).
