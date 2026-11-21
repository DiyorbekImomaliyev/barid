"""Measurement and verification: TOWT baselines, ASHRAE Guideline 14 metrics, savings with uncertainty.

Facts go to code: savings and their intervals are computed here, deterministically, and
written to the ledger as Outcome nodes. No model judgment enters a saving.
"""

from __future__ import annotations

from barid.mv.metrics import DAILY, HOURLY, MONTHLY, FitMetrics, Thresholds, cv_rmse, fit_metrics, nmbe
from barid.mv.outcome import record_outcome
from barid.mv.savings import SavingsResult, verify_savings
from barid.mv.towt import TOWTFit, fit_towt

__all__ = [
    "DAILY",
    "HOURLY",
    "MONTHLY",
    "FitMetrics",
    "SavingsResult",
    "TOWTFit",
    "Thresholds",
    "cv_rmse",
    "fit_metrics",
    "fit_towt",
    "nmbe",
    "record_outcome",
    "verify_savings",
]
