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

Buildings whose schedule changes with a calendar rather than the week (a campus in term,
in Ramadan or on break) get a *modal* TOWT: one TOWT per operating mode, the mode of each
hour coming from a published calendar. ASHRAE Guideline 14 allows schedule indicators as
independent variables; modes with no weekly pattern (closed days, breaks) use 24
hour-of-day bins instead of 168, so every hour of a reporting period has a seen bin.

Further independent variables (*covariates*, such as outdoor humidity ratio, which drives
the latent cooling load that dry-bulb temperature misses in a humid climate) enter linearly,
with separate slopes for occupied and unoccupied hours. In a frame they are the columns
named ``x_<name>``.

Energy is non-negative, so the model predicts ``max(linear model, 0)`` (``floor``; ``None``
for a load that can be negative, such as net-metered electricity, gives plain least squares).
An additive model otherwise predicts negative cooling in the hours when a chiller-fed
building's cooling is effectively off (cool evenings in term, for instance): there the
hour-of-week intercept plus a steep temperature segment falls below zero. The floor is part
of the model, not a correction after it: the coefficients are fitted by least squares on the
floored predictions (:func:`_fit_floored`), because flooring an ordinary least-squares fit
after the fact leaves the remaining hours biased high. Every use of the model (the
Guideline 14 fit statistics, the projected baseline and its uncertainty) sees the same
non-negative predictions; ``n_params`` stays the rank of the full design.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
import pandas as pd

__all__ = [
    "DEFAULT_KNOTS_C",
    "ModalTOWTFit",
    "TOWTFit",
    "covariate_names",
    "fit_modal_towt",
    "fit_towt",
    "segment_temperature",
]

FloatArray = npt.NDArray[np.float64]

DEFAULT_KNOTS_C: tuple[float, ...] = tuple(round((f - 32.0) * 5.0 / 9.0, 2) for f in (40, 55, 65, 80, 90))
HOURS_PER_WEEK = 168
HOURS_PER_DAY = 24
OCCUPIED_POSITIVE_SHARE = 0.65
MIN_SEGMENT_POINTS = 20


def time_of_week(index: pd.DatetimeIndex, period: int = HOURS_PER_WEEK) -> npt.NDArray[np.int64]:
    """Hour of the week (Monday 00:00 = 0 to Sunday 23:00 = 167), or of the day if ``period`` is 24."""
    if period == HOURS_PER_DAY:
        return np.asarray(index.hour, dtype=np.int64)
    if period != HOURS_PER_WEEK:
        msg = f"period must be {HOURS_PER_WEEK} or {HOURS_PER_DAY}, got {period}"
        raise ValueError(msg)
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
    tow: npt.NDArray[np.int64], temperature: FloatArray, load: FloatArray, period: int
) -> npt.NDArray[np.bool_]:
    design = np.column_stack([np.ones_like(temperature), temperature])
    coef, *_ = np.linalg.lstsq(design, load, rcond=None)
    positive = (load - design @ coef) > 0
    share = np.bincount(tow, weights=positive, minlength=period) / np.maximum(
        np.bincount(tow, minlength=period), 1
    )
    return share > OCCUPIED_POSITIVE_SHARE


@dataclass(frozen=True, slots=True)
class TOWTFit:
    """A fitted TOWT baseline."""

    knots_c: tuple[float, ...]
    occupied: npt.NDArray[np.bool_]
    """Mask of occupied bins (hours of the week, or of the day when ``period`` is 24)."""
    coef: FloatArray
    columns: npt.NDArray[np.bool_]
    """Which columns of the full design matrix were identifiable (seen in training)."""
    n_params: int
    seen_bins: npt.NDArray[np.bool_]
    period: int = HOURS_PER_WEEK
    covariates: tuple[str, ...] = ()
    """Names of the extra independent variables, in design order."""
    floor: float | None = 0.0
    """Lower bound on predictions: 0 because energy is non-negative; None for no bound."""

    def design(
        self, index: pd.DatetimeIndex, temperature: npt.ArrayLike, covariates: npt.ArrayLike | None = None
    ) -> FloatArray:
        tow = time_of_week(index, self.period)
        t = np.asarray(temperature, dtype=float)
        return _design(
            tow,
            t,
            occupied=self.occupied,
            knots=self.knots_c,
            period=self.period,
            covariates=_matrix(covariates, t.size),
        )

    def predict(
        self, index: pd.DatetimeIndex, temperature: npt.ArrayLike, covariates: npt.ArrayLike | None = None
    ) -> FloatArray:
        """Baseline load; NaN for hours of the week never seen in training or missing weather."""
        if len(self.covariates) != _matrix(covariates, len(index)).shape[1]:
            msg = f"model expects covariates {self.covariates}"
            raise ValueError(msg)
        full = self.design(index, temperature, covariates)
        out = full[:, self.columns] @ self.coef
        if self.floor is not None:
            out = np.maximum(out, self.floor)  # NaN (missing weather) stays NaN
        tow = time_of_week(index, self.period)
        out[~self.seen_bins[tow]] = np.nan
        return out

    def predict_frame(self, frame: pd.DataFrame) -> FloatArray:
        """Predict for a frame with ``temperature_c`` (and any ``x_`` covariates), indexed by local time."""
        cov = frame[[f"x_{c}" for c in self.covariates]].to_numpy(dtype=float) if self.covariates else None
        return self.predict(pd.DatetimeIndex(frame.index), frame["temperature_c"], cov)


def _matrix(covariates: npt.ArrayLike | None, n: int) -> FloatArray:
    if covariates is None:
        return np.zeros((n, 0))
    matrix = np.asarray(covariates, dtype=float)
    return matrix.reshape(n, -1)


def covariate_names(frame: pd.DataFrame) -> tuple[str, ...]:
    """The ``x_`` columns of a frame, without the prefix."""
    return tuple(str(c)[2:] for c in frame.columns if str(c).startswith("x_"))


def _design(
    tow: npt.NDArray[np.int64],
    temperature: FloatArray,
    *,
    occupied: npt.NDArray[np.bool_],
    knots: Sequence[float],
    period: int = HOURS_PER_WEEK,
    covariates: FloatArray | None = None,
) -> FloatArray:
    n = tow.size
    dummies = np.zeros((n, period))
    dummies[np.arange(n), tow] = 1.0
    occ = occupied[tow].astype(float)
    segments = segment_temperature(temperature, knots) * occ[:, None]
    unoccupied_slope = (temperature * (1.0 - occ))[:, None]
    extra = np.zeros((n, 0)) if covariates is None else covariates
    return np.hstack(
        [dummies, segments, unoccupied_slope, extra * occ[:, None], extra * (1.0 - occ)[:, None]]
    )


def fit_towt(
    index: pd.DatetimeIndex,
    temperature: npt.ArrayLike,
    load: npt.ArrayLike,
    *,
    knots_c: Sequence[float] = DEFAULT_KNOTS_C,
    min_segment_points: int = MIN_SEGMENT_POINTS,
    period: int = HOURS_PER_WEEK,
    covariates: npt.ArrayLike | None = None,
    covariate_names: Sequence[str] = (),
    floor: float | None = 0.0,
) -> TOWTFit:
    """Fit TOWT to hourly load. Rows with missing temperature, load or covariates are ignored."""
    t_all = np.asarray(temperature, dtype=float)
    y_all = np.asarray(load, dtype=float)
    x_all = _matrix(covariates, t_all.size)
    if x_all.shape[1] != len(covariate_names):
        msg = "name every covariate column"
        raise ValueError(msg)
    keep = np.isfinite(t_all) & np.isfinite(y_all) & np.isfinite(x_all).all(axis=1)
    if keep.sum() < period:
        msg = f"TOWT needs at least {period} complete hours, got {int(keep.sum())}"
        raise ValueError(msg)
    tow = time_of_week(index, period)[keep]
    t, y, x = t_all[keep], y_all[keep], x_all[keep]
    knots = _prune_knots(t, knots_c, min_segment_points)
    occupied = _occupied_bins(tow, t, y, period)
    full = _design(tow, t, occupied=occupied, knots=knots, period=period, covariates=x)
    columns = np.any(full != 0.0, axis=0)
    coef, _, rank, _ = np.linalg.lstsq(full[:, columns], y, rcond=None)
    if floor is not None:
        coef = _fit_floored(full[:, columns], y, coef, floor)
    return TOWTFit(
        knots_c=knots,
        occupied=occupied,
        coef=coef,
        columns=columns,
        n_params=int(rank),
        seen_bins=np.bincount(tow, minlength=period) > 0,
        period=period,
        covariates=tuple(covariate_names),
        floor=floor,
    )


FLOORED_FIT_MAX_ITERATIONS = 50


def _fit_floored(design: FloatArray, y: FloatArray, start: FloatArray, floor: float) -> FloatArray:
    """Least squares for the model as used, ``max(design @ coef, floor)``.

    An hour predicted at or below the floor contributes ``(y - floor)**2`` whatever the
    coefficients, so the minimiser is ordinary least squares on the hours predicted above
    the floor; iterate until that set stops changing, keeping the best iterate. Coefficients
    with no support among those hours keep their previous value (their hours stay floored).
    """
    coef = start.copy()

    def loss(c: FloatArray) -> float:
        return float(np.sum((y - np.maximum(design @ c, floor)) ** 2))

    best, best_loss = coef.copy(), loss(coef)
    active = design @ coef > floor
    for _ in range(FLOORED_FIT_MAX_ITERATIONS):
        if not active.any():
            break
        identifiable = np.any(design[active] != 0.0, axis=0)
        target = y[active] - design[active][:, ~identifiable] @ coef[~identifiable]
        coef[identifiable], *_ = np.linalg.lstsq(design[active][:, identifiable], target, rcond=None)
        current = loss(coef)
        if current < best_loss:
            best, best_loss = coef.copy(), current
        following = design @ coef > floor
        if np.array_equal(following, active):
            break
        active = following
    return best


@dataclass(frozen=True, slots=True)
class ModalTOWTFit:
    """One TOWT per operating mode; the mode of each hour comes from a calendar."""

    fits: Mapping[str, TOWTFit]
    n_params: int = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "n_params", sum(f.n_params for f in self.fits.values()))

    def predict(
        self,
        index: pd.DatetimeIndex,
        temperature: npt.ArrayLike,
        modes: npt.ArrayLike,
        covariates: npt.ArrayLike | None = None,
    ) -> FloatArray:
        """Baseline load; NaN for modes (or bins) never seen in the baseline period."""
        t = np.asarray(temperature, dtype=float)
        x = None if covariates is None else _matrix(covariates, t.size)
        mode = np.asarray(modes, dtype=object)
        out = np.full(t.size, np.nan)
        for name, fit in self.fits.items():
            rows = mode == name
            if rows.any():
                out[rows] = fit.predict(index[rows], t[rows], None if x is None else x[rows])
        return out

    def predict_frame(self, frame: pd.DataFrame) -> FloatArray:
        """Predict for a frame with ``temperature_c``, ``mode`` and any ``x_`` covariates."""
        names = covariate_names(frame)
        cov = frame[[f"x_{c}" for c in names]].to_numpy(dtype=float) if names else None
        return self.predict(pd.DatetimeIndex(frame.index), frame["temperature_c"], frame["mode"], cov)


def fit_modal_towt(
    index: pd.DatetimeIndex,
    temperature: npt.ArrayLike,
    load: npt.ArrayLike,
    modes: npt.ArrayLike,
    *,
    periods: Mapping[str, int] | None = None,
    covariates: npt.ArrayLike | None = None,
    covariate_names: Sequence[str] = (),
    knots_c: Sequence[float] = DEFAULT_KNOTS_C,
    min_segment_points: int = MIN_SEGMENT_POINTS,
    floor: float | None = 0.0,
) -> ModalTOWTFit:
    """Fit a TOWT per mode. ``periods`` gives 24 for modes without a weekly pattern (default 168)."""
    t = np.asarray(temperature, dtype=float)
    y = np.asarray(load, dtype=float)
    x = _matrix(covariates, t.size)
    mode = np.asarray(modes, dtype=object)
    fits: dict[str, TOWTFit] = {}
    for name in sorted({str(m) for m in mode}):
        rows = mode == name
        period = (periods or {}).get(name, HOURS_PER_WEEK)
        try:
            fits[name] = fit_towt(
                index[rows],
                t[rows],
                y[rows],
                knots_c=knots_c,
                min_segment_points=min_segment_points,
                period=period,
                covariates=x[rows],
                covariate_names=covariate_names,
                floor=floor,
            )
        except ValueError as error:
            msg = f"mode {name!r}: {error}"
            raise ValueError(msg) from error
    return ModalTOWTFit(fits)
