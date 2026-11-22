"""Diebold-Mariano test with the Harvey-Leybourne-Newbold small-sample correction.

Tests whether two forecasts have equal expected loss, given the series of loss differentials
``d_t = L(a)_t - L(b)_t`` (Diebold and Mariano, 1995). The variance of the mean differential
uses autocovariances up to lag ``h - 1``; Harvey, Leybourne and Newbold (1997) rescale the
statistic and compare it with Student's t on ``n - 1`` degrees of freedom, which keeps the
size honest in short samples.

A negative statistic means forecast ``a`` has the lower loss.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy import stats

__all__ = ["DMResult", "diebold_mariano"]


@dataclass(frozen=True, slots=True)
class DMResult:
    statistic: float
    p_value: float
    mean_difference: float
    n: int
    horizon: int


def diebold_mariano(loss_a: npt.ArrayLike, loss_b: npt.ArrayLike, *, horizon: int = 1) -> DMResult:
    """Two-sided HLN-corrected DM test on paired losses (NaN pairs are dropped)."""
    a = np.asarray(loss_a, dtype=float)
    b = np.asarray(loss_b, dtype=float)
    if a.shape != b.shape:
        msg = "loss series must have the same shape"
        raise ValueError(msg)
    d = (a - b)[np.isfinite(a) & np.isfinite(b)]
    n = int(d.size)
    if horizon < 1 or n <= horizon:
        msg = f"need horizon >= 1 and more than {horizon} paired losses, got {n}"
        raise ValueError(msg)
    mean = float(d.mean())
    centred = d - mean
    autocov = [float(centred[k:] @ centred[: n - k]) / n for k in range(horizon)]
    variance = (autocov[0] + 2.0 * sum(autocov[1:])) / n
    if variance <= 0:  # truncated long-run variance can go negative; fall back to lag 0
        variance = autocov[0] / n
    if variance == 0:  # a constant differential: no evidence either way, or certainty
        if mean == 0:
            return DMResult(0.0, 1.0, mean, n, horizon)
        return DMResult(float(np.copysign(np.inf, mean)), 0.0, mean, n, horizon)
    dm = mean / np.sqrt(variance)
    correction = np.sqrt((n + 1 - 2 * horizon + horizon * (horizon - 1) / n) / n)
    statistic = float(dm * correction)
    p_value = float(2.0 * stats.t.sf(abs(statistic), df=n - 1))
    return DMResult(statistic, p_value, mean, n, horizon)
