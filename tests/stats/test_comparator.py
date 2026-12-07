"""The same-weekday comparator and the shared scoring, on planted series."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from barid.stats import comparator as cmp


def _daily(days: int = 300, boost_from: int | None = None, boost: float = 0.0) -> pd.Series:
    index = pd.date_range("2025-01-05", periods=days, freq="D")
    rng = np.random.default_rng(3)
    level = 100.0 + 20.0 * (index.day_of_week.to_numpy() < 5) + rng.normal(0.0, 2.0, days)
    if boost_from is not None:
        level = level + np.where(np.arange(days) >= boost_from, boost, 0.0)
    return pd.Series(level, index=index)


def test_a_planted_excess_gets_a_high_score_and_a_quiet_series_does_not() -> None:
    quiet = cmp.same_weekday_z(_daily())
    loud = cmp.same_weekday_z(_daily(boost_from=280, boost=400.0))
    assert quiet.dropna().max() < 4.0
    assert loud.iloc[280:].max() > 8.0
    assert loud.iloc[:280].equals(quiet.iloc[:280])


def test_a_score_uses_earlier_days_only() -> None:
    base = _daily()
    changed = base.copy()
    changed.iloc[-1] += 500.0
    assert cmp.same_weekday_z(base).iloc[:-1].equals(cmp.same_weekday_z(changed).iloc[:-1])


def test_daily_energy_drops_incomplete_days() -> None:
    index = pd.date_range("2025-03-01", periods=24 * 3, freq="h")
    series = pd.Series(1.0, index=index).drop(index[30])
    daily = cmp.daily_energy(series)
    assert list(daily) == [24.0, 24.0] and len(daily) == 2


def _rows(raised_days: set[int], meter: str = "M1") -> pd.DataFrame:
    start = dt.date(2025, 4, 1)
    days = [start + dt.timedelta(days=i) for i in range(120)]
    return pd.DataFrame({"meter": meter, "day": days, "raised": [i in raised_days for i in range(120)]})


def test_score_block_counts_detection_and_only_fault_free_months() -> None:
    fault = cmp.Fault("F", dt.date(2025, 4, 10), dt.date(2025, 4, 20), ("M1",))
    block = cmp.score_block(
        _rows({12, 13, 70}),
        [fault],
        fit_end={"M1": dt.date(2025, 1, 1)},
        scoring_start={"M1": dt.date(2025, 4, 1)},
        first=dt.date(2025, 4, 1),
        last=dt.date(2025, 7, 29),
    )
    assert [r["detected"] for r in block["headline"]] == [True]
    months = {c["month"]: c for c in block["clusters"]}
    assert "2025-04" not in months  # touched by the fault
    assert months["2025-05"]["raised"] == 0 and months["2025-06"]["raised"] == 1


def test_summarise_pairs_the_same_meter_months_and_refuses_different_ones() -> None:
    kwargs = {
        "fit_end": {"M1": dt.date(2025, 1, 1)},
        "scoring_start": {"M1": dt.date(2025, 4, 1)},
        "first": dt.date(2025, 4, 1),
        "last": dt.date(2025, 7, 29),
    }
    a = cmp.score_block(_rows(set()), [], **kwargs)
    b = cmp.score_block(_rows(set(range(0, 120, 3))), [], **kwargs)
    out = cmp.summarise({"a": a, "b": b}, draws=200)
    assert out["detectors"]["a"]["false_alarm_rate"] == 0.0
    assert out["detectors"]["b"]["false_alarm_rate"] == pytest.approx(40 / 120, abs=0.02)
    assert out["false_alarm_difference"]["interval"][0] > 0.0
    short = {**kwargs, "last": dt.date(2025, 5, 31)}
    with pytest.raises(ValueError, match="same meter-months"):
        cmp.summarise({"a": a, "b": cmp.score_block(_rows(set()), [], **short)})


def test_the_threshold_is_chosen_on_the_development_days_only() -> None:
    days = [dt.date(2025, 4, 1) + dt.timedelta(days=i) for i in range(120)]
    z = np.where(np.arange(120) < 60, 0.5, 5.0)
    frame = pd.DataFrame({"meter": "M1", "day": days, "z": z})
    kw = {
        "fit_end": {"M1": dt.date(2025, 1, 1)},
        "scoring_start": {"M1": dt.date(2025, 4, 1)},
        "first": dt.date(2025, 4, 1),
    }
    early = cmp.choose_threshold(frame, [], last=dt.date(2025, 5, 31), target=0.05, **kw)
    later = cmp.choose_threshold(frame, [], last=dt.date(2025, 7, 29), target=0.05, **kw)
    assert early["threshold"] == pytest.approx(0.5)
    assert later["threshold"] == pytest.approx(5.0)
