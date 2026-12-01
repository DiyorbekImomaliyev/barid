"""The recovery test (a code check and a power curve, never coverage) and the calibration report
built on it, on synthetic placebo units; the same code check on real BDG2 meters."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.data.bdg2 import BDG2_DIR, Bdg2
from barid.mv import calibrate as cal
from barid.mv.savings import SavingsResult
from barid.stats.metrics import FitMetrics

BuildingFactory = Callable[..., pd.DataFrame]
HAS_BDG2 = (BDG2_DIR / "metadata" / "metadata.csv").exists()


def fake_unit(
    meter: str, site: str, error: float, *, g14: bool = True, baseline_kwh: float = 1000.0
) -> cal.PlaceboUnit:
    """A placebo unit with a chosen error, whose estimator is exactly linear in the saving."""
    saved = error * baseline_kwh
    metered = baseline_kwh - saved
    cv = 20.0 if g14 else 40.0
    placebo = SavingsResult(
        saved_kwh=saved,
        saved_pct=100.0 * error,
        baseline_kwh=baseline_kwh,
        actual_kwh=metered,
        ci_low=saved - 0.02 * baseline_kwh,
        ci_high=saved + 0.02 * baseline_kwh,
        confidence=0.9,
        fsu=1.0,
        fsu_68=1.0,
        meets_g14_fsu=False,
        cv_rmse=cv,
        nmbe=1.0,
        r2=0.9,
        n_baseline=8784,
        n_reporting=8760,
        n_params=170,
        rho=0.8,
    )
    test = FitMetrics(n=8760, n_params=0, cv_rmse_pct=cv, nmbe_pct=1.0, r2=0.8, nmae_pct=10.0)
    injections = tuple(
        cal.Injection(
            share=s, known_kwh=s * metered, saved_kwh=saved + s * metered, baseline_kwh=baseline_kwh
        )
        for s in cal.SHARES
    )
    return cal.PlaceboUnit(meter=meter, site=site, placebo=placebo, test=test, injections=injections)


def synthetic_units(seed: int = 5) -> list[cal.PlaceboUnit]:
    """Three simulated sites of exchangeable errors; one meter in four fails Guideline 14."""
    rng = np.random.default_rng(seed)
    return [
        fake_unit(f"{site}_m{i:02d}", site, float(error), g14=i % 4 != 0)
        for site, n in (("A", 40), ("B", 40), ("C", 30))
        for i, error in enumerate(rng.normal(0.0, 0.08, n))
    ]


NARROW = cal.Bounds(low=-0.05, high=0.08, units=100)


# --- Code check -------------------------------------------------------------------------------


def test_the_estimate_is_the_known_saving_plus_the_placebo_estimate() -> None:
    cases = cal.recovery(synthetic_units(), {"A": NARROW, "B": NARROW, "C": NARROW})
    assert cases
    assert all(c.drift_ok for c in cases)


def test_a_sign_error_is_caught() -> None:
    unit = fake_unit("A_m00", "A", 0.0)
    flipped = tuple(replace(i, saved_kwh=-i.saved_kwh) for i in unit.injections)
    cases = cal.recovery([replace(unit, injections=flipped)], {"A": NARROW})
    assert not any(c.drift_ok for c in cases)
    assert not cases[-1].interval.contains(cases[-1].known_kwh)  # 20 % read as an increase


def test_a_unit_error_is_caught() -> None:
    unit = fake_unit("A_m00", "A", 0.01)
    in_wh = tuple(replace(i, saved_kwh=1000.0 * i.saved_kwh) for i in unit.injections)
    assert not any(c.drift_ok for c in cal.recovery([replace(unit, injections=in_wh)], {"A": NARROW}))


def test_the_code_check_runs_through_the_real_estimator(make_building: BuildingFactory) -> None:
    unit = cal.placebo_unit("Syn_office_A", "Syn", make_building("2016-01-01", 24 * 731, seed=4))
    cases = cal.recovery([unit], {"Syn": NARROW})
    assert [c.share for c in cases] == list(cal.SHARES)
    assert all(c.drift_ok for c in cases)


# --- Never extra coverage ---------------------------------------------------------------------


def test_the_known_saving_is_inside_exactly_where_the_placebo_is_covered() -> None:
    units = synthetic_units()
    bounds = {
        c.group: c.bounds for c in cal.leave_one_group_out([u.site for u in units], [u.error for u in units])
    }
    curve = cal.power_curve(cal.recovery(units, bounds))
    covered = sum(bounds[u.site].covers(u.error) for u in units if u.meets_g14_test)
    assert [p.known_inside for p in curve] == [covered] * len(cal.SHARES)


# --- Power curve ------------------------------------------------------------------------------


def test_the_power_curve_and_the_smallest_verified_share() -> None:
    units = [fake_unit(f"A_m{i}", "A", 0.0) for i in range(5)]
    curve = cal.power_curve(cal.recovery(units, {"A": NARROW}))
    assert [(p.share, p.verified) for p in curve] == [(0.02, 0), (0.05, 0), (0.10, 5), (0.20, 5)]
    assert cal.smallest_verified_share(curve) == 0.10
    assert cal.verified_threshold(units[0], NARROW) == pytest.approx(0.08)  # q_hi of a zero-error meter


def test_no_share_reads_verified_when_the_interval_never_clears_zero() -> None:
    wide = cal.Bounds(low=-0.5, high=0.4, units=100)
    curve = cal.power_curve(cal.recovery([fake_unit("A_m0", "A", 0.0)], {"A": wide}))
    assert cal.smallest_verified_share(curve) is None


def test_a_baseline_failing_guideline_14_is_never_verified() -> None:
    unit = fake_unit("A_m0", "A", 0.0, g14=False)
    unit = replace(unit, test=replace(unit.test, cv_rmse_pct=20.0))  # passes on the reporting year only
    cases = cal.recovery([unit], {"A": NARROW})
    assert cases[-1].interval.shows_saving
    assert not any(c.verified for c in cases)
    assert cal.verified_threshold(unit, NARROW) is None


def test_the_share_for_a_power_is_an_order_statistic() -> None:
    shares = [0.5, 0.1, 0.4, 0.2, 0.3]
    assert cal.share_for_power(shares, 80) == 0.4
    assert cal.share_for_power(shares, 50) == 0.3
    assert cal.share_for_power([], 80) is None


# --- The report -------------------------------------------------------------------------------


def test_the_report_is_complete_finite_and_deterministic(tmp_path: Path) -> None:
    units = synthetic_units()
    summary = cal.summarise(units, considered=len(units) + 1)
    json.dumps(summary, allow_nan=False)
    assert summary["data"]["simulated"] is False  # the BDG2 report's own label; these units are fakes
    assert (summary["selection"]["considered"], summary["selection"]["fitted"]) == (111, 110)
    assert summary["coverage"]["pooled"]["units"] == 110
    assert summary["recovery"]["meters"] == sum(u.meets_g14_test for u in units)
    assert summary["recovery"]["code_check"]["passed"]

    first = cal.write_reports(tmp_path / "one", summary, units)
    second = cal.write_reports(tmp_path / "two", summary, units)
    assert [p.read_bytes() for p in first] == [p.read_bytes() for p in second]


def test_the_markdown_states_the_measured_coverage_against_the_target() -> None:
    units = synthetic_units()
    summary = cal.summarise(units, considered=len(units))
    text = cal.markdown(summary)
    pooled = summary["coverage"]["pooled"]
    verdict = "meets" if pooled["within_target"] else "misses"
    assert f"{pooled['coverage_pct']:.1f} % pooled over 110 real meters, which {verdict}" in text
    assert "not coverage" in text
    assert "chosen after the headline was known" in text


def test_the_meter_table_has_one_row_per_meter() -> None:
    units = synthetic_units()
    rows = list(csv.DictReader(io.StringIO(cal.meters_csv(units))))
    assert len(rows) == len(units)
    assert {r["meets_g14_2017"] for r in rows} == {"True", "False"}
    assert rows[0]["meter"] == "A_m00"


# --- Real meters ------------------------------------------------------------------------------


@pytest.mark.data
@pytest.mark.skipif(not HAS_BDG2, reason="BDG2 not downloaded")
def test_the_code_check_holds_on_real_meters() -> None:
    units = cal.placebo_units(Bdg2(), cal.calibration_meters()[:3])
    assert len(units) == 3
    for unit in units:
        assert all(
            abs(i.saved_kwh - i.known_kwh - unit.placebo.saved_kwh) <= cal.DRIFT_TOLERANCE * i.baseline_kwh
            for i in unit.injections
        )
