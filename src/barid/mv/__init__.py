"""Measurement and verification: TOWT baselines, ASHRAE Guideline 14 metrics, savings with uncertainty.

Facts go to code: savings and their intervals are computed here, deterministically, and
written to the ledger as Outcome nodes. No model judgment enters a saving.
"""

from __future__ import annotations

from barid.mv.impact import DEFAULT_FACTORS, Impact, ImpactFactors, MeterKind, impact
from barid.mv.outcome import OUTCOME_CONTRACT, Measurement, Verdict, outcome_properties, record_outcome
from barid.mv.savings import SavingsResult, fit_baseline, verify_savings
from barid.mv.towt import ModalTOWTFit, TOWTFit, fit_modal_towt, fit_towt
from barid.stats.metrics import DAILY, HOURLY, MONTHLY, FitMetrics, Thresholds, cv_rmse, fit_metrics, nmbe

__all__ = [
    "DAILY",
    "DEFAULT_FACTORS",
    "HOURLY",
    "MONTHLY",
    "OUTCOME_CONTRACT",
    "FitMetrics",
    "Impact",
    "ImpactFactors",
    "Measurement",
    "MeterKind",
    "ModalTOWTFit",
    "SavingsResult",
    "TOWTFit",
    "Thresholds",
    "Verdict",
    "cv_rmse",
    "fit_baseline",
    "fit_metrics",
    "fit_modal_towt",
    "fit_towt",
    "impact",
    "nmbe",
    "outcome_properties",
    "record_outcome",
    "verify_savings",
]
