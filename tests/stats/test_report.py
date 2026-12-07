"""Results by slice, the Ramadan-shape function and the committed ``reports/ml`` files."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.mv.calibrate import conformal_bounds
from barid.stats import report

REPO = Path(__file__).resolve().parents[2]


def test_exact_interval_matches_known_values() -> None:
    low, high = report.exact_interval(7, 10)
    assert (low, high) == pytest.approx((0.3475, 0.9333), abs=1e-3)
    assert report.exact_interval(0, 5)[0] == 0.0
    assert report.exact_interval(5, 5)[1] == 1.0
    assert report.exact_interval(0, 0) == (0.0, 1.0)


def test_bootstrap_interval_is_deterministic_and_brackets_the_median() -> None:
    values = np.random.default_rng(0).normal(10, 2, 80)
    first, second = report.bootstrap_interval(values), report.bootstrap_interval(values)
    assert first == second
    assert first[0] < float(np.median(values)) < first[1]


def test_conformal_quantiles_follow_the_rule_of_the_calibration_module() -> None:
    errors = np.random.default_rng(1).normal(0, 0.05, 57)
    bounds = conformal_bounds(errors)
    assert bounds is not None
    assert report.conformal_quantiles(errors) == (bounds.low, bounds.high)
    assert report.conformal_quantiles(errors[:10]) is None  # a 90 % interval needs 19 units


def test_small_slices_are_marked_not_dropped() -> None:
    rows = report.build_slices(REPO)["rows"]
    small = [r for r in rows if r["n"] < report.SMALL_SLICE]
    assert small and all(r["small"] for r in small)
    assert all(not r["small"] for r in rows if r["n"] >= report.SMALL_SLICE)
    assert all(r["low"] <= r["value"] <= r["high"] or r["interval"].startswith("mean plus") for r in rows)


def test_slice_headlines_agree_with_the_reports_they_come_from() -> None:
    rows = report.build_slices(REPO)["rows"]
    quality = json.loads((REPO / "reports/mv/bdg2_baseline_quality.json").read_text())
    row = next(
        r
        for r in rows
        if r["model"].startswith("savings baseline")
        and r["slice"] == "all sites"
        and "share meeting" in r["metric"]
    )
    assert row["n"] == quality["overall"]["meters"]
    assert row["value"] == pytest.approx(quality["overall"]["test_meets_g14_pct"], abs=0.05)


def test_the_committed_reports_are_current() -> None:
    for name, build in (
        ("slices", report.build_slices),
        ("leakage", report.build_leakage),
        ("ramadan", report.build_ramadan),
        ("fault_cost", report.build_fault_cost),
    ):
        if name == "ramadan" and not (REPO / report.TETOUAN_FILE).exists():
            continue  # D009 is fetched on demand; the committed report needs it to be rebuilt
        committed = json.loads((REPO / "reports" / "ml" / f"{name}.json").read_text())
        assert committed == json.loads(json.dumps(build(REPO))), (
            f"reports/ml/{name}.json is stale: run `uv run python -m barid.stats.report`"
        )


def _meters(night_boost: float, peak_shift: int) -> pd.Series:
    """Ten weeks of hourly load with Ramadan in weeks 4 to 7; a planted night rise and peak move."""
    index = pd.date_range("2017-04-03", periods=24 * 7 * 10, freq="h")
    hour = index.hour.to_numpy()
    base = (
        60.0
        + 30.0 * np.exp(-(((hour - 20) % 24) ** 2) / 8.0)
        + np.random.default_rng(0).normal(0, 0.5, index.size)
    )
    ramadan = (index >= "2017-04-24") & (index < "2017-05-22")
    shifted = 60.0 + 30.0 * np.exp(-(((hour - 20 - peak_shift) % 24) ** 2) / 8.0)
    night = np.isin(hour, [0, 1, 2, 3]) * night_boost
    load = np.where(ramadan, shifted + night, base)
    return pd.Series(load, index=index)


def test_ramadan_shape_finds_a_planted_night_rise_and_peak_move() -> None:
    result = report.ramadan_shape(_meters(25.0, -1), ramadan=(dt.date(2017, 4, 24), dt.date(2017, 5, 21)))
    assert result["ran"]
    ratio, low, high = result["comparisons"]["before"]["night_ratio"]
    assert low > 1.3 and ratio > 1.3 and high >= ratio
    assert result["peak_hour"]["before"]["hour"] == 20
    assert result["peak_hour"]["ramadan"]["hour"] == 19


def test_ramadan_shape_reports_no_effect_when_none_is_planted() -> None:
    result = report.ramadan_shape(_meters(0.0, 0), ramadan=(dt.date(2017, 4, 24), dt.date(2017, 5, 21)))
    low, high = result["comparisons"]["before"]["night_ratio"][1:]
    assert low < 1.0 < high
    assert result["peak_hour"]["before"]["hour"] == result["peak_hour"]["ramadan"]["hour"]


def test_ramadan_shape_refuses_too_little_data() -> None:
    result = report.ramadan_shape(
        _meters(0.0, 0).iloc[:48], ramadan=(dt.date(2017, 4, 24), dt.date(2017, 5, 21))
    )
    assert result["ran"] is False
