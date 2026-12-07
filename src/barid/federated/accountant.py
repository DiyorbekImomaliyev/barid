"""Privacy accounting for client-level DP-FedAvg with full participation.

Every round releases the sum of the clients' clipped updates plus Gaussian noise of standard
deviation ``sigma * clip`` (``sigma`` is the noise multiplier). Two federations are
neighbours when one client's data is replaced by none (its clipped update set to zero, the
zero-out relation of Kairouz et al., 2021), so the sum moves by at most ``clip`` and each
round is a Gaussian mechanism with sensitivity 1 in units of ``clip``. Every client takes part
in every round, so there is no subsampling to amplify privacy.

Three accountants, from tightest to loosest; for this mechanism each is an upper bound on the
next one up, which the tests check:

* **exact** (the figure Barid reports): ``T`` adaptive Gaussian rounds with noise multiplier
  ``sigma`` are exactly ``mu``-GDP with ``mu = sqrt(T) / sigma`` (Dong, Roth and Su, 2022,
  Corollary 3.3), and ``mu``-GDP holds at ``(epsilon, delta)`` exactly when
  ``delta = Phi(-epsilon/mu + mu/2) - e^epsilon Phi(-epsilon/mu - mu/2)`` (their Corollary 2.13;
  Balle and Wang, 2018, Theorem 8). Solving that for ``epsilon`` loses nothing.
* **RDP**: Renyi DP of order ``alpha`` is ``T alpha / (2 sigma^2)`` (Mironov, 2017,
  Proposition 7), converted with the improved bound of Canonne, Kamath and Steinke (2020,
  Proposition 12), minimised over a grid of orders. This is what most DP libraries print.
* **zCDP**: ``rho = T / (2 sigma^2)`` and ``epsilon = rho + 2 sqrt(rho ln(1/delta))`` (Bun and
  Steinke, 2016, Propositions 1.3 and 1.6).

None of them covers what the protocol discloses outside the noisy sums: enrolment metadata
(sample counts, the clustering signature) and any hyperparameter chosen on the same data.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
import numpy.typing as npt
from scipy.special import log_ndtr, ndtr

__all__ = [
    "DEFAULT_DELTA",
    "RDP_ORDERS",
    "calibrate_noise",
    "epsilon_exact",
    "epsilon_rdp",
    "epsilon_zcdp",
    "gaussian_delta",
    "gaussian_rdp",
    "rdp_to_epsilon",
]

F64 = npt.NDArray[np.float64]

DEFAULT_DELTA = 1e-5
"""Below 1/n for any federation Barid could have; the conventional choice for client-level DP."""

RDP_ORDERS: tuple[float, ...] = tuple(float(a) for a in 1.0 + np.geomspace(1e-3, 1e3, 4001))
"""Renyi orders from 1.001 to 1001, log-spaced: wide enough for epsilon from 0.01 to 10^5."""


def _check(sigma: float, rounds: int, delta: float) -> None:
    if sigma < 0 or rounds < 0:
        msg = f"need sigma >= 0 and rounds >= 0, got sigma={sigma}, rounds={rounds}"
        raise ValueError(msg)
    if not 0 < delta < 1:
        msg = f"delta must be in (0, 1), got {delta}"
        raise ValueError(msg)


def gaussian_delta(mu: float, epsilon: float) -> float:
    """The smallest delta at which a ``mu``-GDP mechanism is ``(epsilon, delta)``-DP."""
    if mu <= 0:
        return 0.0
    if math.isinf(mu):
        return 1.0
    a = -epsilon / mu + mu / 2.0
    b = -epsilon / mu - mu / 2.0
    # e^epsilon * Phi(b) in log space: e^epsilon overflows long before the product does.
    return max(0.0, float(ndtr(a)) - math.exp(epsilon + float(log_ndtr(b))))


def epsilon_exact(sigma: float, rounds: int, delta: float = DEFAULT_DELTA) -> float:
    """Exact epsilon of ``rounds`` Gaussian rounds with noise multiplier ``sigma``.

    ``inf`` without noise (``sigma == 0``); ``0`` before the first round.
    """
    _check(sigma, rounds, delta)
    if rounds == 0:
        return 0.0
    if sigma == 0:
        return math.inf
    mu = math.sqrt(rounds) / sigma
    if gaussian_delta(mu, 0.0) <= delta:
        return 0.0
    upper = max(1.0, epsilon_zcdp(sigma, rounds, delta))
    while gaussian_delta(mu, upper) > delta:  # never more than a step or two: zCDP is an upper bound
        upper *= 2.0
    return _root(lambda e: gaussian_delta(mu, e) - delta, 0.0, upper)


def gaussian_rdp(sigma: float, rounds: int, orders: Sequence[float] = RDP_ORDERS) -> F64:
    """Renyi DP of ``rounds`` Gaussian rounds at each order (sensitivity 1, noise ``sigma``)."""
    alpha = np.asarray(orders, dtype=float)
    if sigma == 0:
        return np.full(alpha.shape, math.inf)
    return rounds * alpha / (2.0 * sigma**2)


def rdp_to_epsilon(orders: Sequence[float], rdp: Sequence[float], delta: float) -> tuple[float, float]:
    """``(epsilon, best order)`` from Renyi DP curves, with the improved conversion.

    ``epsilon = rdp + log(1 - 1/alpha) - log(delta * alpha) / (alpha - 1)`` (Canonne, Kamath and
    Steinke, 2020, Proposition 12). Orders at or below 1.01 are skipped, where the bound is
    numerically unstable; an order whose divergence is tiny gives epsilon 0 through the
    Kullback-Leibler bound ``delta <= sqrt(1 - exp(-rdp))``.
    """
    if not 0 < delta < 1:
        msg = f"delta must be in (0, 1), got {delta}"
        raise ValueError(msg)
    alpha = np.asarray(orders, dtype=float)
    divergence = np.asarray(rdp, dtype=float)
    if alpha.shape != divergence.shape or np.any(alpha < 1) or np.any(divergence < 0):
        msg = "need one non-negative divergence per order, every order >= 1"
        raise ValueError(msg)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        eps = divergence + np.log1p(-1.0 / alpha) - np.log(delta * alpha) / (alpha - 1.0)
    eps = np.where(alpha > 1.01, eps, math.inf)
    eps = np.where(delta**2 + np.expm1(-divergence) > 0, 0.0, eps)
    eps = np.where(np.isnan(eps), math.inf, eps)
    best = int(np.argmin(eps))
    return max(0.0, float(eps[best])), float(alpha[best])


def epsilon_rdp(sigma: float, rounds: int, delta: float = DEFAULT_DELTA) -> float:
    """Epsilon from the RDP accountant over :data:`RDP_ORDERS`."""
    _check(sigma, rounds, delta)
    if rounds == 0:
        return 0.0
    return rdp_to_epsilon(RDP_ORDERS, gaussian_rdp(sigma, rounds).tolist(), delta)[0]


def epsilon_zcdp(sigma: float, rounds: int, delta: float = DEFAULT_DELTA) -> float:
    """Epsilon from zero-concentrated DP: ``rho + 2 sqrt(rho ln(1/delta))``, ``rho = T / (2 sigma^2)``."""
    _check(sigma, rounds, delta)
    if rounds == 0:
        return 0.0
    if sigma == 0:
        return math.inf
    rho = rounds / (2.0 * sigma**2)
    return rho + 2.0 * math.sqrt(rho * math.log(1.0 / delta))


def calibrate_noise(epsilon: float, rounds: int, delta: float = DEFAULT_DELTA) -> float:
    """The noise multiplier at which ``rounds`` rounds cost exactly ``epsilon`` (exact accountant)."""
    if epsilon <= 0 or rounds < 1:
        msg = f"need epsilon > 0 and rounds >= 1, got {epsilon}, {rounds}"
        raise ValueError(msg)
    _check(1.0, rounds, delta)
    mu = _root(lambda m: gaussian_delta(m, epsilon) - delta, 1e-6, 1e4)
    return math.sqrt(rounds) / mu


def _root(f: Callable[[float], float], low: float, high: float) -> float:
    """Bisection for the sign change of a monotone ``f`` on ``[low, high]``, to 1e-13 relative."""
    f_low = f(low)
    if f_low * f(high) > 0:
        msg = f"no sign change on [{low}, {high}]"
        raise ValueError(msg)
    for _ in range(200):
        mid = 0.5 * (low + high)
        f_mid = f(mid)
        if f_mid == 0:
            return mid
        if (f_mid > 0) == (f_low > 0):
            low, f_low = mid, f_mid
        else:
            high = mid
        if high - low <= 1e-13 * max(abs(high), 1e-300):
            break
    return 0.5 * (low + high)
