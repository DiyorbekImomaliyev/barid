"""The time-of-week-and-temperature (TOWT) baseline, after LBNL.

Method (Mathieu, Price, Kiliccote and Piette, 2011, "Quantifying changes in building
electricity use, with application to demand response", IEEE Trans. Smart Grid 2(3); and
LBNL-4944E):

1. Each hour of the week (168 bins) gets its own intercept, which captures schedules.
2. Load depends on outdoor temperature piecewise-linearly, with knots at 40, 55, 65, 80
   and 90 degF (LBNL RMV2.0 defaults, here in degC). Knots with too little data on one side
   are dropped so no segment is fitted to a handful of points.
3. Hours of the week are split into occupied and unoccupied modes: fit load ~ temperature,
   and call a bin occupied when its residuals are positive more than 65 % of the time.
   Occupied hours get the piecewise temperature response; unoccupied hours a single slope.

The model is linear in its parameters, so one least-squares solve fits it, and the number
of parameters Guideline 14 needs is simply the rank of the design matrix.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

__all__ = ["DEFAULT_KNOTS_C", "TOWTFit", "fit_towt", "segment_temperature"]

FloatArray = npt.NDArray[np.float64]

DEFAULT_KNOTS_C: tuple[float, ...] = tuple(round((f - 32.0) * 5.0 / 9.0, 2) for f in (40, 55, 65, 80, 90))
HOURS_PER_WEEK = 168
OCCUPIED_POSITIVE_SHARE = 0.65
MIN_SEGMENT_POINTS = 20


def time_of_week(index: pd.DatetimeIndex) -> npt.NDArray[np.int64]:
    """Hour of the week, Monday 00:00 = 0 to Sunday 23:00 = 167."""
    return np.asarray(index.day_of_week * 24 + index.hour, dtype=np.int64)


def segment_temperature(temperature: npt.ArrayLike, knots: Sequence[float]) -> FloatArray:
    """Split temperature into ``len(knots) + 1`` components that sum back to it.

    Component j is the part of T that lies between knot j-1 and knot j, so a linear model on
    the components is a continuous piecewise-linear function of T.
    """
    t = np.asarray(temperature, dtype=float)
    bounds = [-np.inf, *knots, np.inf]
    columns: list[FloatArray] = []
    for lower, upper in itertools.pairwise(bounds):
        if np.isinf(lower):
            columns.append(np.minimum(t, upper))
        elif np.isinf(upper):
            columns.append(np.maximum(t - lower, 0.0))
        else:
            columns.append(np.clip(t - lower, 0.0, upper - lower))
    return np.column_stack(columns)


def _prune_knots(temperature: FloatArray, knots: Sequence[float], min_points: int) -> tuple[float, ...]:
    """Drop knots until every segment holds at least ``min_points`` observations."""
    kept = sorted(knots)
    while kept:
        counts = np.histogram(temperature, bins=[-np.inf, *kept, np.inf])[0]
        sparse = np.flatnonzero(counts < min_points)
        if sparse.size == 0:
            break
        segment = int(sparse[0])
        kept.pop(min(segment, len(kept) - 1))
    return tuple(kept)


def _occupied_bins(
    tow: npt.NDArray[np.int64], temperature: FloatArray, load: FloatArray
) -> npt.NDArray[np.bool_]:
    design = np.column_stack([np.ones_like(temperature), temperature])
    coef, *_ = np.linalg.lstsq(design, load, rcond=None)
    positive = (load - design @ coef) > 0
    share = np.bincount(tow, weights=positive, minlength=HOURS_PER_WEEK) / np.maximum(
        np.bincount(tow, minlength=HOURS_PER_WEEK), 1
    )
    return share > OCCUPIED_POSITIVE_SHARE


@dataclass(frozen=True, slots=True)
class TOWTFit:
    """A fitted TOWT baseline."""

    knots_c: tuple[float, ...]
    occupied: npt.NDArray[np.bool_]
    """Length-168 mask of occupied hours of the week."""
    coef: FloatArray
    columns: npt.NDArray[np.bool_]
    """Which columns of the full design matrix were identifiable (seen in training)."""
    n_params: int
    seen_bins: npt.NDArray[np.bool_]

    def design(self, index: pd.DatetimeIndex, temperature: npt.ArrayLike) -> FloatArray:
        return _design(time_of_week(index), np.asarray(temperature, dtype=float), self.occupied, self.knots_c)

    def predict(self, index: pd.DatetimeIndex, temperature: npt.ArrayLike) -> FloatArray:
        """Baseline load; NaN for hours of the week never seen in training or missing weather."""
        full = self.design(index, temperature)
        out = full[:, self.columns] @ self.coef
        tow = time_of_week(index)
        out[~self.seen_bins[tow]] = np.nan
        return out


def _design(
    tow: npt.NDArray[np.int64],
    temperature: FloatArray,
    occupied: npt.NDArray[np.bool_],
    knots: Sequence[float],
) -> FloatArray:
    n = tow.size
    dummies = np.zeros((n, HOURS_PER_WEEK))
    dummies[np.arange(n), tow] = 1.0
    occ = occupied[tow].astype(float)
    segments = segment_temperature(temperature, knots) * occ[:, None]
    unoccupied_slope = (temperature * (1.0 - occ))[:, None]
    return np.hstack([dummies, segments, unoccupied_slope])


def fit_towt(
    index: pd.DatetimeIndex,
    temperature: npt.ArrayLike,
    load: npt.ArrayLike,
    *,
    knots_c: Sequence[float] = DEFAULT_KNOTS_C,
    min_segment_points: int = MIN_SEGMENT_POINTS,
) -> TOWTFit:
    """Fit TOWT to hourly load. Rows with missing temperature or load are ignored."""
    t_all = np.asarray(temperature, dtype=float)
    y_all = np.asarray(load, dtype=float)
    keep = np.isfinite(t_all) & np.isfinite(y_all)
    if keep.sum() < HOURS_PER_WEEK:
        msg = f"TOWT needs at least {HOURS_PER_WEEK} complete hours, got {int(keep.sum())}"
        raise ValueError(msg)
    tow = time_of_week(index)[keep]
    t, y = t_all[keep], y_all[keep]
    knots = _prune_knots(t, knots_c, min_segment_points)
    occupied = _occupied_bins(tow, t, y)
    full = _design(tow, t, occupied, knots)
    columns = np.any(full != 0.0, axis=0)
    coef, _, rank, _ = np.linalg.lstsq(full[:, columns], y, rcond=None)
    return TOWTFit(
        knots_c=knots,
        occupied=occupied,
        coef=coef,
        columns=columns,
        n_params=int(rank),
        seen_bins=np.bincount(tow, minlength=HOURS_PER_WEEK) > 0,
    )
