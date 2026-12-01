"""Guideline 14 metrics and the TOWT baseline."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from barid.mv.towt import DEFAULT_KNOTS_C, fit_modal_towt, fit_towt, segment_temperature, time_of_week
from barid.stats.metrics import HOURLY, MONTHLY, cv_rmse, fit_metrics, lag1_autocorrelation, nmbe


def test_metrics_by_hand() -> None:
    y = np.array([10.0, 12.0, 14.0, 16.0])
    yhat = np.array([11.0, 11.0, 15.0, 15.0])
    # residuals -1, 1, -1, 1: SSE 4, mean 13
    assert cv_rmse(y, yhat, n_params=0) == pytest.approx(100 * np.sqrt(4 / 4) / 13)
    assert cv_rmse(y, yhat, n_params=2) == pytest.approx(100 * np.sqrt(4 / 2) / 13)
    assert nmbe(y, yhat, n_params=0) == pytest.approx(0.0)
    assert nmbe(y, y - 1.0, n_params=1) == pytest.approx(100 * 4 / (3 * 13))  # under-prediction is positive


def test_metrics_skip_missing_pairs_and_validate() -> None:
    y = np.array([1.0, np.nan, 3.0, 5.0])
    yhat = np.array([1.0, 2.0, np.nan, 5.0])
    assert fit_metrics(y, yhat, n_params=0).n == 2
    with pytest.raises(ValueError, match="length"):
        cv_rmse([1.0, 2.0], [1.0], n_params=0)
    with pytest.raises(ValueError, match="parameters"):
        cv_rmse([1.0, 2.0], [1.0, 2.0], n_params=2)
    with pytest.raises(ValueError, match=">= 0"):
        nmbe([1.0, 2.0], [1.0, 2.0], n_params=-1)


def test_thresholds() -> None:
    good = fit_metrics([10.0, 11.0, 12.0, 13.0], [10.5, 11.0, 11.5, 13.0], n_params=0)
    assert good.meets(HOURLY)
    assert good.r2 > 0.8
    biased = fit_metrics([10.0, 10.0, 10.0], [8.0, 8.0, 8.0], n_params=0)
    assert biased.nmbe_pct == pytest.approx(20.0)
    assert not biased.meets(MONTHLY)
    assert np.isnan(biased.r2)


def test_lag1_autocorrelation() -> None:
    rng = np.random.default_rng(0)
    e = np.zeros(20_000)
    for i in range(1, e.size):
        e[i] = 0.8 * e[i - 1] + rng.normal()
    assert lag1_autocorrelation(e) == pytest.approx(0.8, abs=0.02)
    assert lag1_autocorrelation(np.zeros(5)) == 0.0


def test_segments_sum_to_temperature() -> None:
    t = np.array([-5.0, 10.0, 20.0, 30.0, 40.0])
    parts = segment_temperature(t, DEFAULT_KNOTS_C)
    assert parts.shape == (5, len(DEFAULT_KNOTS_C) + 1)
    assert np.allclose(parts.sum(axis=1), t)
    assert DEFAULT_KNOTS_C == (4.44, 12.78, 18.33, 26.67, 32.22)


def test_time_of_week() -> None:
    index = pd.DatetimeIndex(["2016-01-04 00:00", "2016-01-10 23:00"])  # Monday, Sunday
    assert time_of_week(index).tolist() == [0, 167]


def test_towt_recovers_a_scheduled_building(building_year: pd.DataFrame) -> None:
    fit = fit_towt(
        pd.DatetimeIndex(building_year.index), building_year["temperature_c"], building_year["load_kwh"]
    )
    pred = fit.predict(pd.DatetimeIndex(building_year.index), building_year["temperature_c"])
    metrics = fit_metrics(building_year["load_kwh"], pred, n_params=fit.n_params)
    assert metrics.meets(HOURLY)
    assert metrics.cv_rmse_pct < 10
    assert abs(metrics.nmbe_pct) < 1e-6  # least squares with intercepts is unbiased in-sample
    # Weekday office hours are occupied; nights and weekends are not.
    assert fit.occupied[0 * 24 + 10] and fit.occupied[4 * 24 + 15]
    assert not fit.occupied[0 * 24 + 3] and not fit.occupied[6 * 24 + 12]
    # Sparse cold segment (no hours below 4.4 degC) is pruned.
    assert DEFAULT_KNOTS_C[0] not in fit.knots_c
    assert fit.n_params <= 168 + len(fit.knots_c) + 2


def test_towt_unseen_hours_and_validation(building_year: pd.DataFrame) -> None:
    weekdays = building_year[pd.DatetimeIndex(building_year.index).day_of_week < 5]
    fit = fit_towt(pd.DatetimeIndex(weekdays.index), weekdays["temperature_c"], weekdays["load_kwh"])
    sunday = pd.DatetimeIndex(["2017-01-08 12:00"])
    assert np.isnan(fit.predict(sunday, [20.0])[0])
    with pytest.raises(ValueError, match="complete hours"):
        fit_towt(
            pd.DatetimeIndex(building_year.index[:100]),
            building_year["temperature_c"][:100],
            building_year["load_kwh"][:100],
        )


def test_modal_towt_and_covariates(make_building: Callable[..., pd.DataFrame]) -> None:
    frame = make_building("2016-01-01", 24 * 120, seed=3, noise=2.0)
    rng = np.random.default_rng(0)
    humidity = rng.uniform(5, 20, len(frame))
    index = pd.DatetimeIndex(frame.index)
    mode = np.where(index.month == 2, "break", "term")
    load = frame["load_kwh"].to_numpy() * np.where(mode == "break", 0.5, 1.0) + 3.0 * humidity
    plain = fit_towt(index, frame["temperature_c"], load)
    modal = fit_modal_towt(
        index,
        frame["temperature_c"],
        load,
        mode,
        periods={"break": 24},
        covariates=humidity[:, None],
        covariate_names=("w",),
    )
    assert modal.fits["break"].period == 24
    assert modal.n_params == sum(f.n_params for f in modal.fits.values())
    test = pd.DataFrame({"temperature_c": frame["temperature_c"], "mode": mode, "x_w": humidity}, index=index)
    err_modal = np.nanmean((modal.predict_frame(test) - load) ** 2)
    err_plain = np.nanmean((plain.predict(index, frame["temperature_c"]) - load) ** 2)
    assert err_modal < 0.5 * err_plain
    with pytest.raises(ValueError, match="covariates"):
        modal.fits["term"].predict(index, frame["temperature_c"])
    with pytest.raises(ValueError, match="period"):
        fit_towt(index, frame["temperature_c"], load, period=12)
    with pytest.raises(ValueError, match="mode 'x'"):
        fit_modal_towt(index[:10], frame["temperature_c"][:10], load[:10], ["x"] * 10)


def test_baseline_predictions_are_never_negative() -> None:
    # A cooling load that is off below 20 degC and scheduled: the additive model goes negative there.
    rng = np.random.default_rng(5)
    index = pd.date_range("2016-01-01", periods=24 * 200, freq="h")
    hours = index.hour.to_numpy()
    temperature = (
        22 + 10 * np.sin(np.arange(index.size) * 2 * np.pi / (24 * 200)) + 3 * np.sin(hours / 24 * 2 * np.pi)
    )
    occupied = (hours >= 8) & (hours < 18)
    load = np.maximum(temperature - 20, 0) * (8.0 * occupied + 1.0) + rng.normal(0, 0.3, index.size).clip(0)
    plain = fit_towt(index, temperature, load, floor=None)
    floored = fit_towt(index, temperature, load)
    assert np.nanmin(plain.predict(index, temperature)) < 0  # the problem this guards against
    cold = temperature - 8.0  # colder than anything in training: extrapolation must stay non-negative
    assert np.nanmin(floored.predict(index, temperature)) >= 0.0
    assert np.nanmin(floored.predict(index, cold)) >= 0.0
    modes = np.where(occupied, "on", "off")
    modal = fit_modal_towt(index, temperature, load, modes)
    assert np.nanmin(modal.predict(index, temperature, modes)) >= 0.0
    assert np.nanmin(modal.predict(index, cold, modes)) >= 0.0
    # Fitted for the floored model, so it beats flooring an ordinary fit after the fact.
    post_hoc = np.maximum(plain.predict(index, temperature), 0.0)
    assert np.sum((load - floored.predict(index, temperature)) ** 2) <= np.sum((load - post_hoc) ** 2)
    assert floored.n_params == plain.n_params
