# Unexplained-energy detector

## Model details

- What it is: a daily detector that says a meter used more than its baseline explains, and how sure it is. A calendar-aware TOWT baseline per meter (the family used for savings) gives each day an expected energy; the residual is scored, bounded by an adaptive conformal band (Gibbs and Candes 2021) and watched by a one-sided CUSUM. A day is raised when it and the day before are above the band, or the CUSUM trips. Only an upward excess is raised.
- Code: `src/barid/mv/anomaly.py`; every threshold is in `DetectorConfig` and fixed before scoring.
- Version: Barid 0.1.0 (`pyproject.toml`).
- Data source: simulated (the QA-DOH campus twin, whose planted faults are the ground truth). There is no real-meter evaluation.
- Licence: code under the repository `LICENSE`.

## Intended use

Flag a meter that has drifted up (a schedule left on, a valve stuck) and size the excess in kWh of electricity, with chilled-water excess restated as plant electricity. It raises a question for a person; it does not diagnose a cause.

**Not for:** a fault already present in the first fit window (the baseline calls it normal); meters whose baseline fails the CV(RMSE) gate (they are not judged); a lasting step up is flagged until a person accepts it, there is no auto-acceptance.

## Data

Simulated campus meters, fit on the first 190<!--=reports/mv/anomaly_detection.json#config.fit_days:d--> days, recalibrated every 56<!--=reports/mv/anomaly_detection.json#config.calibration_days:d--> days on earlier unflagged days only (`reports/mv/anomaly_detection.json`). The design was settled on the development period and frozen; the figures quoted here are the test period, from 2025-04-01 to 2026-10-31 (`reports/mv/anomaly_detection.json`).

## Method

1. Baseline: one of three declared candidates, chosen by forward validation inside the fit window.
2. Score: the residual divided by the expected energy plus a floor.
3. Band: adaptive conformal upper limit on the last unflagged days of the same operating mode; target miscoverage 0.05<!--=reports/mv/anomaly_detection.json#config.alpha:.2f--> (`reports/mv/anomaly_detection.json`).
4. Drift: CUSUM on the same scores.
5. Raise: persistence of 2<!--=reports/mv/anomaly_detection.json#config.persistence:d--> days above the band, or the CUSUM (`reports/mv/anomaly_detection.json`).

## Metrics

All simulated; test period (`reports/mv/anomaly_detection.json`, `reports/ml/slices.json`).

| Result | Value | Interval | Source |
|---|---:|---|---|
| Planted faults found | 3<!--=reports/mv/anomaly_detection.json#evaluation.test.detected:d--> of 6<!--=reports/mv/anomaly_detection.json#evaluation.test.planted_faults:d--> | | `reports/mv/anomaly_detection.json` |
| Median delay to the first raised day, days | 8<!--=reports/mv/anomaly_detection.json#evaluation.test.median_delay_days:.0f--> | | `reports/mv/anomaly_detection.json` |
| False-alarm days among fault-free judged meter-days | 6.0<!--=reports/ml/slices.json#rows[model~unexplained&slice=all].value:.1f--> % | exact: 5.3<!--=reports/ml/slices.json#rows[model~unexplained&slice=all].low:.1f--> to 6.8<!--=reports/ml/slices.json#rows[model~unexplained&slice=all].high:.1f--> | `reports/ml/slices.json` |
| Fault-free meter-months with any alarm | 33<!--=reports/mv/anomaly_detection.json#evaluation.test.fault_free.meter_months_with_alarm:d--> of 137<!--=reports/mv/anomaly_detection.json#evaluation.test.fault_free.meter_months:d--> | | `reports/mv/anomaly_detection.json` |

The comparator (`reports/ml/anomaly_comparator.json`, simulated data, same meter-days, one scoring rule): a day is raised when its energy is more than 1.0<!--=reports/ml/anomaly_comparator.json#comparator.threshold:.1f--> standard deviations above the mean of the same weekday of the previous eight weeks. It sees daily energy only. Its threshold was chosen on the development days before 2025-04-01, never on the judged test days.

- Faults found (`reports/ml/anomaly_comparator.json`): the detector 3<!--=reports/ml/anomaly_comparator.json#rows[which=detector].detected:d--> of 6<!--=reports/ml/anomaly_comparator.json#rows[which=detector].faults:d--> (exact interval 11.8<!--=reports/ml/anomaly_comparator.json#rows[which=detector].detection_low_pct:.1f--> to 88.2<!--=reports/ml/anomaly_comparator.json#rows[which=detector].detection_high_pct:.1f--> %), the comparator 6<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].detected:d--> of 6<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].faults:d--> (54.1<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].detection_low_pct:.1f--> to 100.0<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].detection_high_pct:.1f--> %). The intervals overlap: six faults cannot separate them, but the detector does not beat the comparator on detection.
- False-alarm days (`reports/ml/anomaly_comparator.json`): the detector 6.0<!--=reports/ml/anomaly_comparator.json#rows[which=detector].false_alarm_pct:.1f--> % (3.7<!--=reports/ml/anomaly_comparator.json#rows[which=detector].false_alarm_low_pct:.1f--> to 8.5<!--=reports/ml/anomaly_comparator.json#rows[which=detector].false_alarm_high_pct:.1f--> %), the comparator 16.2<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].false_alarm_pct:.1f--> % (13.4<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].false_alarm_low_pct:.1f--> to 19.4<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].false_alarm_high_pct:.1f--> %), a difference of 10.2<!--=reports/ml/anomaly_comparator.json#rows[which=difference].false_alarm_pct:.1f--> points (6.5<!--=reports/ml/anomaly_comparator.json#rows[which=difference].false_alarm_low_pct:.1f--> to 13.9<!--=reports/ml/anomaly_comparator.json#rows[which=difference].false_alarm_high_pct:.1f-->) over 137<!--=reports/ml/anomaly_comparator.json#rows[which=difference].meter_months:d--> fault-free meter-months resampled in pairs. The detector is quieter and the gap is outside the interval.
- On the development days (`reports/ml/anomaly_comparator.json`) the comparator's false-alarm rate was 4.3<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].development_false_alarm_pct:.1f--> %, which is where its threshold was set; on the test days it was 16.2<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].false_alarm_pct:.1f--> %. The threshold did not carry across seasons, so this is the comparator as a facilities team would tune it, not its best case.

Plainly (`reports/ml/anomaly_comparator.json`): the detector does not beat the plain comparator on faults found, and it beats it on false alarms. It finds three faults the comparator also finds, misses three the comparator finds, and its median delay is longer (8.0<!--=reports/ml/anomaly_comparator.json#rows[which=detector].median_delay_days:.1f--> days against 4.0<!--=reports/ml/anomaly_comparator.json#rows[which=comparator].median_delay_days:.1f-->). Its advantage is the lower false-alarm rate; the data here do not say why it misses those three. Three faults the detector did not judge at all (its baseline missed Guideline 14 on its own fit) are found by the comparator (`reports/ml/anomaly_comparator.md`).

## Slices

False-alarm days by slice, with exact intervals (`reports/ml/slices.json`): summer 1.9<!--=reports/ml/slices.json#rows[model~unexplained&slice=summer].value:.1f--> %, shoulder 6.2<!--=reports/ml/slices.json#rows[model~unexplained&slice=shoulder].value:.1f--> %, winter 12.8<!--=reports/ml/slices.json#rows[model~unexplained&slice=winter].value:.1f--> %, Ramadan 4.6<!--=reports/ml/slices.json#rows[model~unexplained&slice=ramadan].value:.1f--> % over 240<!--=reports/ml/slices.json#rows[model~unexplained&slice=ramadan].n:d--> days (marked small there), weekends 5.9<!--=reports/ml/slices.json#rows[model~unexplained&slice=weekend].value:.1f--> %. Slices overlap. Winter is the weak season. Building-type cuts are not in the committed report.

## Failure cases

- Faults on meters whose baseline fails the gate are not judged: 6<!--=reports/mv/anomaly_detection.json#evaluation.test.planted_faults:d--> faults were planted, 3<!--=reports/mv/anomaly_detection.json#evaluation.test.detected:d--> found, the others include those not judged (`reports/mv/anomaly_detection.json`).
- Of raised days, 93<!--=reports/mv/anomaly_detection.json#evaluation.test.day_precision_counts.raised_in_window:d--> fell inside a planted fault window and 250<!--=reports/mv/anomaly_detection.json#evaluation.test.day_precision_counts.raised_outside_windows:d--> outside (`reports/mv/anomaly_detection.json`): most raised days are not planted faults.
- A drift alarm takes days to wind down after a fault ends; those days are neither a hit nor a false alarm.

## Privacy

No personal data. Meters are the twin's simulated meters.

## Leakage checks

`tests/test_leakage.py`: a verdict never changes when later scores change (a centred smoother trips the same guard); a day's expected energy never changes when later days are altered (a fit that ignores the training mask trips it); fit, calibration and scoring windows are in time order. `tests/mv/test_anomaly.py` holds the detector's own causality tests.

## Reproduce

```
uv run barid stores build qa-doh-campus
uv run python -m barid.stats.report
uv run python scripts/compare_unexplained_energy.py
uv run pytest tests/test_leakage.py tests/mv/test_anomaly.py
```
