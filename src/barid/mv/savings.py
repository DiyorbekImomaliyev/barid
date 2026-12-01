"""Avoided energy use with ASHRAE Guideline 14 fractional savings uncertainty (FSU).

Savings are what the baseline model says the building would have used in the reporting
period, minus what it did use (IPMVP "avoided energy use"). Their uncertainty follows
Guideline 14-2014 Annex B (after Reddy and Claridge, 2000)::

    FSU = t * 1.26 * CV * sqrt((n / n') * (1 + 2 / n') * (1 / m)) / F
    n'  = n * (1 - rho) / (1 + rho)

with ``CV`` the baseline CV(RMSE) as a fraction, ``n`` and ``m`` the baseline and reporting
point counts, ``rho`` the lag-1 autocorrelation of the baseline residuals, ``F`` the savings
fraction and ``t`` Student's t at the chosen confidence with ``n - p`` degrees of freedom.

Hourly residuals are strongly autocorrelated, so ``n'`` is often a twentieth of ``n``;
ignoring that would shrink the interval about four-fold. The 1.26 factor was derived for
monthly models, and the formula's accuracy on hourly data has been questioned (Koran et al.,
2017), so the interval is reported as Guideline 14 defines it rather than as exact.
Guideline 14 asks for FSU below 50 % at 68 % confidence; that check is reported separately
from the interval, which is given at the caller's confidence (90 % by default).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
from scipy import stats

from barid.mv.towt import ModalTOWTFit, TOWTFit, covariate_names, fit_modal_towt, fit_towt
from barid.stats.metrics import fit_metrics, lag1_autocorrelation

__all__ = [
    "G14_FSU_CONFIDENCE",
    "G14_MAX_FSU",
    "METHOD",
    "BaselineEvidence",
    "SavingsResult",
    "fit_baseline",
    "verify_savings",
]

METHOD = "TOWT baseline (LBNL); savings uncertainty per ASHRAE Guideline 14-2014 Annex B"
G14_FSU_CONFIDENCE = 0.68
G14_MAX_FSU = 0.5
_HOUR = pd.Timedelta(hours=1)


def _effective_n(n: int, rho: float) -> float:
    rho = min(max(rho, 0.0), 0.99)  # negative autocorrelation would inflate n; Guideline 14 does not
    return n * (1.0 - rho) / (1.0 + rho)


@dataclass(frozen=True, slots=True)
class BaselineEvidence:
    """What the uncertainty formula needs to know about a baseline and a reporting period."""

    cv: float
    """Baseline CV(RMSE) as a fraction (in-sample, n - p)."""
    n: int
    n_params: int
    m: int
    """Reporting-period points."""
    rho: float
    """Lag-1 autocorrelation of the baseline residuals."""

    def relative_uncertainty(self, confidence: float) -> float:
        """Half-width of the savings interval as a fraction of the reporting-period baseline."""
        n_eff = _effective_n(self.n, self.rho)
        t = float(stats.t.ppf(0.5 + confidence / 2.0, df=self.n - self.n_params))
        return t * 1.26 * self.cv * float(np.sqrt((self.n / n_eff) * (1.0 + 2.0 / n_eff) / self.m))

    def fsu(self, savings_fraction: float, confidence: float) -> float:
        """Guideline 14 fractional savings uncertainty (a fraction)."""
        if savings_fraction == 0:
            return float("inf")
        return self.relative_uncertainty(confidence) / abs(savings_fraction)


@dataclass(frozen=True, slots=True)
class SavingsResult:
    """Verified savings for one meter over one reporting period."""

    saved_kwh: float
    saved_pct: float
    baseline_kwh: float
    actual_kwh: float
    ci_low: float
    ci_high: float
    confidence: float
    fsu: float
    """Fractional savings uncertainty at ``confidence``."""
    fsu_68: float
    meets_g14_fsu: bool
    cv_rmse: float
    """Baseline CV(RMSE), percent, in-sample with n - p (Guideline 14 baseline fitness)."""
    nmbe: float
    r2: float
    n_baseline: int
    n_reporting: int
    n_params: int
    rho: float
    method: str = METHOD

    def as_properties(self) -> dict[str, Any]:
        """Flat, JSON- and Cypher-friendly properties."""
        return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def _residual_series(index: pd.DatetimeIndex, residuals: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    """Residuals on a regular hourly grid, so gaps break autocorrelation pairs instead of joining them."""
    series = pd.Series(residuals, index=index).sort_index()
    grid = pd.date_range(series.index.min(), series.index.max(), freq=_HOUR)
    return series.reindex(grid).to_numpy(dtype=float)


def fit_baseline(
    baseline: pd.DataFrame, *, periods: Mapping[str, int] | None = None, floor: float | None = 0.0
) -> TOWTFit | ModalTOWTFit:
    """TOWT, or a modal TOWT when the frame has a ``mode`` column (an operating calendar).

    Columns named ``x_<name>`` enter as covariates.
    """
    index = pd.DatetimeIndex(baseline.index)
    names = covariate_names(baseline)
    cov = baseline[[f"x_{c}" for c in names]].to_numpy(dtype=float) if names else None
    t, y = baseline["temperature_c"], baseline["load_kwh"]
    if "mode" in baseline.columns:
        return fit_modal_towt(
            index, t, y, baseline["mode"], periods=periods, covariates=cov, covariate_names=names, floor=floor
        )
    return fit_towt(index, t, y, covariates=cov, covariate_names=names, floor=floor)


def verify_savings(
    baseline: pd.DataFrame,
    reporting: pd.DataFrame,
    *,
    confidence: float = 0.90,
    model: TOWTFit | ModalTOWTFit | None = None,
    periods: Mapping[str, int] | None = None,
    method: str = METHOD,
    floor: float | None = 0.0,
) -> tuple[SavingsResult, TOWTFit | ModalTOWTFit]:
    """Fit TOWT on ``baseline`` and measure avoided energy use over ``reporting``.

    Both frames are hourly, indexed by local timestamp, with ``temperature_c`` and ``load_kwh``
    (and ``mode`` for a modal TOWT; ``periods`` as in :func:`~barid.mv.towt.fit_modal_towt`).
    Pass ``model`` to reuse a fitted baseline. Predictions are floored at ``floor`` (energy
    is non-negative; see :mod:`barid.mv.towt`); ``None`` fits plain least squares. Returns
    the result and the fitted model (for plotting the counterfactual).
    """
    fitted = model or fit_baseline(baseline, periods=periods, floor=floor)
    base_index = pd.DatetimeIndex(baseline.index)
    base_pred = fitted.predict_frame(baseline)
    base_actual = baseline["load_kwh"].to_numpy(dtype=float)
    goodness = fit_metrics(base_actual, base_pred, n_params=fitted.n_params)
    rho = lag1_autocorrelation(_residual_series(base_index, base_actual - base_pred))

    report_pred = fitted.predict_frame(reporting)
    report_actual = reporting["load_kwh"].to_numpy(dtype=float)
    valid = np.isfinite(report_pred) & np.isfinite(report_actual)
    if not valid.any():
        msg = "no reporting-period hours with both a baseline prediction and a metered value"
        raise ValueError(msg)
    baseline_kwh = float(report_pred[valid].sum())
    actual_kwh = float(report_actual[valid].sum())
    saved = baseline_kwh - actual_kwh
    fraction = saved / baseline_kwh
    m = int(valid.sum())
    cv = goodness.cv_rmse_pct / 100.0
    evidence = BaselineEvidence(cv=cv, n=goodness.n, n_params=fitted.n_params, m=m, rho=rho)
    half_width = evidence.relative_uncertainty(confidence) * baseline_kwh
    fsu_68 = evidence.fsu(fraction, G14_FSU_CONFIDENCE)
    result = SavingsResult(
        saved_kwh=saved,
        saved_pct=100.0 * fraction,
        baseline_kwh=baseline_kwh,
        actual_kwh=actual_kwh,
        ci_low=saved - half_width,
        ci_high=saved + half_width,
        confidence=confidence,
        fsu=evidence.fsu(fraction, confidence),
        fsu_68=fsu_68,
        meets_g14_fsu=fsu_68 < G14_MAX_FSU,
        cv_rmse=goodness.cv_rmse_pct,
        nmbe=goodness.nmbe_pct,
        r2=goodness.r2,
        n_baseline=goodness.n,
        n_reporting=m,
        n_params=fitted.n_params,
        rho=rho,
        method=method,
    )
    return result, fitted
