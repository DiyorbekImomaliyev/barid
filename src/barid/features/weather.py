"""Weather-derived load drivers: cooling degree-hours and the building's thermal memory.

A building does not respond to the current temperature alone. Its envelope and contents
store heat, so the load at 16:00 also depends on the morning and on yesterday. Lagged
temperatures and trailing means give a regression or a small network that memory without
using past load, which keeps the features available for a building with no meter history.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

__all__ = [
    "DEFAULT_CDH_BASES_C",
    "DEFAULT_LAGS_H",
    "DEFAULT_ROLLING_H",
    "cooling_degree_hours",
    "lagged_temperatures",
    "thermal_memory",
]

DEFAULT_CDH_BASES_C = (18.0, 21.0, 24.0, 27.0)
"""18 degC is the conventional CDD base; the higher bases separate mild from extreme heat,
which matters in a climate where most hours are above 18 degC."""

DEFAULT_LAGS_H = (1, 3, 6, 24)
DEFAULT_ROLLING_H = (24, 72)


def _check_hourly(temperature: pd.Series) -> None:
    if not isinstance(temperature.index, pd.DatetimeIndex):
        msg = "temperature must be indexed by a DatetimeIndex"
        raise TypeError(msg)
    steps = np.diff(temperature.index.as_unit("s").asi8)
    if steps.size and not np.all(steps == 3600):
        msg = "temperature must be a regular hourly series (reindex and fill gaps first)"
        raise ValueError(msg)


def cooling_degree_hours(
    temperature: pd.Series, bases: Iterable[float] = DEFAULT_CDH_BASES_C
) -> pd.DataFrame:
    """max(T - base, 0) for each base, one column ``cdh_<base>`` per base (degC-hours per hour)."""
    values = temperature.to_numpy(dtype=float)
    return pd.DataFrame(
        {f"cdh_{base:g}": np.maximum(values - base, 0.0) for base in bases},
        index=temperature.index,
    )


def lagged_temperatures(temperature: pd.Series, lags_h: Iterable[int] = DEFAULT_LAGS_H) -> pd.DataFrame:
    """T shifted by each lag in hours, one column ``t_lag_<h>`` each; the first hours are NaN."""
    _check_hourly(temperature)
    return pd.DataFrame({f"t_lag_{lag}": temperature.shift(lag) for lag in lags_h}, index=temperature.index)


def thermal_memory(temperature: pd.Series, windows_h: Iterable[int] = DEFAULT_ROLLING_H) -> pd.DataFrame:
    """Trailing mean temperature over each window (current hour included), ``t_mean_<h>h``.

    Partial windows at the start of the series are averaged over the hours available, so a
    model can start predicting from the first hour instead of discarding a warm-up period.
    """
    _check_hourly(temperature)
    return pd.DataFrame(
        {f"t_mean_{w}h": temperature.rolling(w, min_periods=1).mean() for w in windows_h},
        index=temperature.index,
    )
