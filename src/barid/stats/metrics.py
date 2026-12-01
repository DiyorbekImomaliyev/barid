"""ASHRAE Guideline 14 goodness-of-fit metrics.

Both metrics divide by ``n - p`` (Guideline 14-2014, Annex B), where ``p`` is the number of
parameters fitted *on the data being scored*:

* scoring a baseline on the period it was fitted to, ``p`` is the model's parameter count,
  because in-sample residuals are optimistic by exactly those degrees of freedom;
* scoring a forecast on data the model never saw, nothing was fitted to those residuals, so
  ``p = 0``.

``n_params`` is therefore a required keyword, so every caller states which case it is in.
NMBE keeps the Guideline 14 sign: positive means the model under-predicts.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

__all__ = [
    "DAILY",
    "HOURLY",
    "MONTHLY",
    "FitMetrics",
    "Thresholds",
    "cv_rmse",
    "fit_metrics",
    "lag1_autocorrelation",
    "nmbe",
]

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Calibration limits in percent (Guideline 14-2014; NREL/TP-5500-70865 quotes them)."""

    cv_rmse_pct: float
    nmbe_pct: float


HOURLY = Thresholds(cv_rmse_pct=30.0, nmbe_pct=10.0)
DAILY = Thresholds(cv_rmse_pct=25.0, nmbe_pct=10.0)
MONTHLY = Thresholds(cv_rmse_pct=15.0, nmbe_pct=5.0)


def _paired(actual: npt.ArrayLike, predicted: npt.ArrayLike) -> tuple[FloatArray, FloatArray]:
    y = np.asarray(actual, dtype=float).ravel()
    yhat = np.asarray(predicted, dtype=float).ravel()
    if y.shape != yhat.shape:
        msg = f"actual and predicted differ in length ({y.size} vs {yhat.size})"
        raise ValueError(msg)
    keep = np.isfinite(y) & np.isfinite(yhat)
    return y[keep], yhat[keep]


def _dof(n: int, n_params: int) -> int:
    if n_params < 0:
        msg = "n_params must be >= 0"
        raise ValueError(msg)
    if n - n_params <= 0:
        msg = f"need more observations ({n}) than parameters ({n_params})"
        raise ValueError(msg)
    return n - n_params


def _mean(y: FloatArray) -> float:
    """Mean actual value; NaN when it is not positive, since both metrics are then undefined."""
    mean = float(np.mean(y))
    return mean if mean > 0 else float("nan")


def cv_rmse(actual: npt.ArrayLike, predicted: npt.ArrayLike, *, n_params: int) -> float:
    """Coefficient of variation of the RMSE, in percent of the mean actual value."""
    y, yhat = _paired(actual, predicted)
    dof = _dof(y.size, n_params)
    return float(100.0 * np.sqrt(np.sum((y - yhat) ** 2) / dof) / _mean(y))


def nmbe(actual: npt.ArrayLike, predicted: npt.ArrayLike, *, n_params: int) -> float:
    """Normalised mean bias error, in percent of the mean actual value."""
    y, yhat = _paired(actual, predicted)
    dof = _dof(y.size, n_params)
    return float(100.0 * np.sum(y - yhat) / (dof * _mean(y)))


def lag1_autocorrelation(residuals: npt.ArrayLike) -> float:
    """Lag-1 autocorrelation of a residual series in time order (NaN pairs are skipped)."""
    e = np.asarray(residuals, dtype=float).ravel()
    e = e - np.nanmean(e)
    pairs = np.isfinite(e[1:]) & np.isfinite(e[:-1])
    denominator = np.nansum(e**2)
    if denominator == 0 or not pairs.any():
        return 0.0
    return float(np.sum(e[1:][pairs] * e[:-1][pairs]) / denominator)


@dataclass(frozen=True, slots=True)
class FitMetrics:
    """Guideline 14 metrics for one model on one dataset."""

    n: int
    n_params: int
    cv_rmse_pct: float
    nmbe_pct: float
    r2: float
    nmae_pct: float
    """Mean absolute error in percent of the mean actual value (scale-free, unlike MAE)."""

    def meets(self, thresholds: Thresholds = HOURLY) -> bool:
        return self.cv_rmse_pct <= thresholds.cv_rmse_pct and abs(self.nmbe_pct) <= thresholds.nmbe_pct


def fit_metrics(actual: npt.ArrayLike, predicted: npt.ArrayLike, *, n_params: int) -> FitMetrics:
    """All metrics at once, on the finite pairs of ``actual`` and ``predicted``."""
    y, yhat = _paired(actual, predicted)
    residual_ss = float(np.sum((y - yhat) ** 2))
    total_ss = float(np.sum((y - np.mean(y)) ** 2))
    return FitMetrics(
        n=int(y.size),
        n_params=n_params,
        cv_rmse_pct=cv_rmse(y, yhat, n_params=n_params),
        nmbe_pct=nmbe(y, yhat, n_params=n_params),
        r2=1.0 - residual_ss / total_ss if total_ss > 0 else float("nan"),
        nmae_pct=float(100.0 * np.mean(np.abs(y - yhat)) / _mean(y)),
    )
