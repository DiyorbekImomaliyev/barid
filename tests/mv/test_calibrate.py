"""Placebo-calibrated savings intervals: the conformal core, coverage leaving one group out, the
leakage guard and one placebo unit, on synthetic data; the frozen BDG2 meter list on real data;
and ``proofs.json`` against the committed calibration report."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from barid.data.bdg2 import BDG2_DIR, Bdg2
from barid.export.proofs import FORMAT, build_proofs, proofs_json, write_proofs
from barid.export.wire import ExportError
from barid.mv import calibrate as cal

BuildingFactory = Callable[..., pd.DataFrame]
HAS_BDG2 = (BDG2_DIR / "metadata" / "metadata.csv").exists()


# --- Split conformal --------------------------------------------------------------------------


def test_a_90_percent_interval_needs_19_units() -> None:
    assert cal.min_units(0.10) == 19
    assert cal.min_units(0.20) == 9
    assert cal.conformal_bounds(np.arange(18.0)) is None
    assert cal.conformal_bounds(np.arange(19.0)) is not None


def test_bounds_are_the_conformal_order_statistics() -> None:
    nineteen = cal.conformal_bounds(np.arange(19.0, 0.0, -1.0))  # unsorted on purpose
    assert nineteen is not None
    assert (nineteen.low, nineteen.high, nineteen.units) == (1.0, 19.0, 19)
    # n = 39: ranks floor(40 * 0.05) = 2 and ceil(40 * 0.95) = 38
    thirty_nine = cal.conformal_bounds(np.arange(1.0, 40.0))
    assert thirty_nine is not None
    assert (thirty_nine.low, thirty_nine.high) == (2.0, 38.0)


def test_non_finite_placebo_errors_are_refused() -> None:
    with pytest.raises(ValueError, match="finite"):
        cal.conformal_bounds([0.1, float("nan")] * 20)


def test_the_interval_holds_the_truth_exactly_when_the_error_is_covered() -> None:
    bounds = cal.Bounds(low=-0.2, high=0.1, units=100)
    baseline, truth = 1000.0, 50.0
    for error in (-0.3, -0.2, -0.05, 0.0, 0.1, 0.15):
        interval = cal.calibrated_interval(truth + error * baseline, baseline, bounds)
        assert interval.contains(truth) == bounds.covers(error)


def test_the_interval_is_asymmetric_like_the_errors() -> None:
    interval = cal.calibrated_interval(100.0, 1000.0, cal.Bounds(low=-0.2, high=0.1, units=100))
    assert (interval.low_kwh, interval.high_kwh) == pytest.approx((0.0, 300.0))
    assert not interval.shows_saving  # a lower end at zero is not above zero
    assert interval.level == pytest.approx(0.9)


def test_the_interval_needs_a_positive_baseline() -> None:
    with pytest.raises(ValueError, match="positive"):
        cal.calibrated_interval(1.0, 0.0, cal.Bounds(low=-0.1, high=0.1, units=19))


# --- Coverage, leaving one group out ----------------------------------------------------------


def test_the_target_band_is_inclusive_and_exact() -> None:
    assert cal.within_target(85, 100)
    assert cal.within_target(95, 100)
    assert cal.within_target(17, 20)
    assert not cal.within_target(84, 100)
    assert not cal.within_target(96, 100)


def test_the_binomial_interval_brackets_the_share() -> None:
    low, high = cal.exact_interval(90, 100)
    assert low < 0.9 < high
    assert cal.exact_interval(0, 10)[0] == 0.0
    assert cal.exact_interval(10, 10)[1] == 1.0


def test_exchangeable_groups_reach_the_target_coverage() -> None:
    rng = np.random.default_rng(7)
    groups = [g for g in "abc" for _ in range(400)]
    result = cal.leave_one_group_out(groups, list(rng.normal(0.02, 0.1, size=1200)))
    pooled = sum(c.covered for c in result) / sum(c.units for c in result)
    assert pooled == pytest.approx(0.90, abs=0.03)
    assert all(c.within_target for c in result)


def test_a_group_never_calibrates_itself_and_its_own_shift_shows() -> None:
    rng = np.random.default_rng(11)
    groups = np.array(["a"] * 100 + ["b"] * 100 + ["c"] * 30)
    errors = np.concatenate([rng.normal(0, 0.05, 200), rng.normal(0.5, 0.05, 30)])
    result = {c.group: c for c in cal.leave_one_group_out(list(groups), list(errors))}
    assert result["c"].bounds == cal.conformal_bounds(errors[groups != "c"])
    assert result["c"].coverage < 0.1  # a year shift the other groups did not share


def test_too_few_units_outside_a_group_is_an_error_not_a_pass() -> None:
    with pytest.raises(ValueError, match="too few calibration units"):
        cal.leave_one_group_out(["a"] * 30 + ["b"] * 5, [0.0] * 35)


# --- Leakage guard ----------------------------------------------------------------------------


def test_every_fit_hour_is_earlier_than_every_scored_hour(make_building: BuildingFactory) -> None:
    frame = make_building("2016-01-01", 24 * 731, seed=2)
    baseline, reporting = cal.split_years(frame)
    assert baseline.index.max() < reporting.index.min()
    assert set(pd.DatetimeIndex(baseline.index).year) == {2016}
    assert set(pd.DatetimeIndex(reporting.index).year) == {2017}


def test_scoring_before_or_during_the_fit_is_refused(make_building: BuildingFactory) -> None:
    frame = make_building("2016-01-01", 24 * 731, seed=2)
    with pytest.raises(cal.LeakageError):
        cal.split_years(frame, fit_year=2017, test_year=2016)
    index = pd.DatetimeIndex(frame.index)
    with pytest.raises(cal.LeakageError):
        cal.check_time_order(index[:100], index[99:200])
    cal.check_time_order(index[:100], index[100:200])


def test_a_placebo_unit_on_a_synthetic_meter(make_building: BuildingFactory) -> None:
    unit = cal.placebo_unit("Syn_office_A", "Syn", make_building("2016-01-01", 24 * 731, seed=3))
    assert abs(unit.error) < 0.05  # the same building in both years: no shift, no saving
    assert unit.meets_g14_baseline
    assert unit.meets_g14_test
    assert [i.share for i in unit.injections] == list(cal.SHARES)
    assert unit.placebo.n_reporting == unit.test.n


# --- The frozen calibration set (real data) ---------------------------------------------------


def test_the_manifest_freezes_213_hot_site_meters() -> None:
    meters = cal.calibration_meters()
    assert len(meters) == len(set(meters)) == 213
    assert {site for _, site in meters} == {"Fox", "Bull", "Panther"}
    assert all(meter.startswith(f"{site}_") for meter, site in meters)


@pytest.mark.data
@pytest.mark.skipif(not HAS_BDG2, reason="BDG2 not downloaded")
def test_the_selection_rule_still_gives_the_frozen_meters() -> None:
    assert cal.select_meters(Bdg2()) == cal.calibration_meters()


# --- proofs.json --------------------------------------------------------------------------------


def _report() -> dict[str, Any]:
    return json.loads((cal.REPORT_DIR / cal.REPORT_JSON).read_text(encoding="utf-8"))


def test_proofs_carry_the_committed_figures_unchanged() -> None:
    report = _report()
    proofs = build_proofs(report)
    savings = proofs["savings_interval"]
    assert proofs["format"] == FORMAT
    assert savings["simulated"] is False
    assert savings["coverage"]["pooled"] == report["coverage"]["pooled"]
    assert savings["coverage"]["by_site"] == report["coverage"]["by_site"]
    assert savings["fit"] == report["fit"]
    assert savings["recovery"]["power"] == report["recovery"]["power"]
    assert "not coverage" in savings["recovery"]["label"]


def test_proofs_json_is_deterministic_bytes() -> None:
    first, second = proofs_json(), proofs_json()
    assert first == second
    assert first.endswith(b"\n")
    assert json.loads(first)["savings_interval"]["source"] == "reports/mv/calibration/bdg2_calibration.json"


def test_write_proofs_puts_the_file_in_the_bundle(tmp_path: Path) -> None:
    path = write_proofs(tmp_path / "bundle")
    assert path == tmp_path / "bundle" / "proofs.json"
    assert path.read_bytes() == proofs_json()


def test_proofs_fail_closed_without_the_report(tmp_path: Path) -> None:
    with pytest.raises(ExportError, match="calibration report"):
        proofs_json(tmp_path / "missing.json")
