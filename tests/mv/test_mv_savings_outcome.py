"""Savings with Guideline 14 uncertainty, and the Outcome writer."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from barid.mv.outcome import record_outcome
from barid.mv.savings import BaselineEvidence, verify_savings
from barid.schema import Label
from barid.store import merge_nodes, open_store

Scenario = Callable[[float], tuple[pd.DataFrame, pd.DataFrame]]


@pytest.fixture
def scenario(make_building: Callable[..., pd.DataFrame]) -> Scenario:
    def build(saving: float) -> tuple[pd.DataFrame, pd.DataFrame]:
        baseline = make_building("2016-01-01", 24 * 366, seed=3)
        reporting = make_building("2017-01-01", 24 * 120, seed=4)
        reporting["load_kwh"] *= 1.0 - saving
        return baseline, reporting

    return build


def test_planted_saving_is_recovered_with_honest_interval(scenario: Scenario) -> None:
    baseline, reporting = scenario(0.10)
    result, _ = verify_savings(baseline, reporting)
    assert result.saved_pct == pytest.approx(10.0, abs=1.0)
    assert result.ci_low < 0.10 * result.baseline_kwh < result.ci_high
    assert result.meets_g14_fsu
    assert 0.4 < result.rho < 0.9  # AR(1) noise at 0.6 survives into the residuals
    assert result.fsu > result.fsu_68  # 90 % interval is wider than the 68 % one
    assert result.cv_rmse < 30 and result.n_reporting == 24 * 120


def test_no_saving_interval_straddles_zero(scenario: Scenario) -> None:
    baseline, reporting = scenario(0.0)
    result, _ = verify_savings(baseline, reporting)
    assert result.ci_low < 0 < result.ci_high
    assert not result.meets_g14_fsu


def test_autocorrelation_widens_the_interval() -> None:
    independent = BaselineEvidence(cv=0.2, n=8760, n_params=170, m=2000, rho=0.0)
    correlated = BaselineEvidence(cv=0.2, n=8760, n_params=170, m=2000, rho=0.9)
    anti = BaselineEvidence(cv=0.2, n=8760, n_params=170, m=2000, rho=-0.5)
    assert correlated.fsu(0.1, 0.68) / independent.fsu(0.1, 0.68) == pytest.approx(np.sqrt(19.0), rel=0.02)
    assert anti.fsu(0.1, 0.68) == independent.fsu(0.1, 0.68)
    assert independent.fsu(0.0, 0.68) == float("inf")


def test_fsu_matches_the_guideline_formula_by_hand() -> None:
    evidence = BaselineEvidence(cv=0.15, n=1000, n_params=10, m=500, rho=0.5)
    n_eff = 1000 * 0.5 / 1.5
    t = 1.6464  # Student t, 90 % two-sided, 990 dof
    expected = t * 1.26 * 0.15 * np.sqrt((1000 / n_eff) * (1 + 2 / n_eff) / 500) / 0.2
    assert evidence.fsu(0.2, 0.90) == pytest.approx(expected, rel=1e-3)


def test_reporting_period_without_predictions_is_rejected(scenario: Scenario) -> None:
    baseline, reporting = scenario(0.1)
    reporting["temperature_c"] = np.nan
    with pytest.raises(ValueError, match="no reporting-period hours"):
        verify_savings(baseline, reporting)


def test_record_outcome_links_intervention(scenario: Scenario) -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.INTERVENTION, [{"id": "I1", "action": "raise setpoint", "status": "applied"}])
    result, _ = verify_savings(*scenario(0.1))
    assert record_outcome(db, "I1", result, simulated=True, extra={"store": "test"}) == "I1-outcome"
    record_outcome(db, "I1", result, simulated=True)  # idempotent
    row = db.execute(
        "MATCH (:Intervention {id: 'I1'})-[:VERIFIED_BY]->(o:Outcome) "
        "RETURN count(o) AS n, o.saved_kwh AS kwh, o.simulated AS sim, o.method AS method, o.store AS store"
    ).single()
    assert row["n"] == 1 and row["sim"] is True and row["store"] == "test"
    assert row["kwh"] == pytest.approx(result.saved_kwh, rel=1e-6)
    assert "TOWT" in row["method"]


def test_record_outcome_requires_the_intervention(scenario: Scenario) -> None:
    db = open_store(":memory:")
    result, _ = verify_savings(*scenario(0.1))
    with pytest.raises(LookupError):
        record_outcome(db, "missing", result, simulated=False)
    assert db.execute("MATCH (o:Outcome) RETURN count(o) AS n").single()["n"] == 0
