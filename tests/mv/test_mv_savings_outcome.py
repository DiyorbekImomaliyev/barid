"""Savings with Guideline 14 uncertainty, and the Outcome writer."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from barid.mv.impact import MeterKind
from barid.mv.outcome import (
    OUTCOME_CONTRACT,
    Measurement,
    Verdict,
    check_outcome,
    outcome_properties,
    record_outcome,
    verdict,
)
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


MEASUREMENT = Measurement(
    "B1-M-CHW",
    MeterKind.CHILLED_WATER,
    (dt.date(2016, 1, 1), dt.date(2016, 12, 31)),
    (dt.date(2017, 1, 1), dt.date(2017, 4, 30)),
)


def test_record_outcome_links_intervention(scenario: Scenario) -> None:
    db = open_store(":memory:")
    merge_nodes(db, Label.INTERVENTION, [{"id": "I1", "action": "raise setpoint", "status": "applied"}])
    result, _ = verify_savings(*scenario(0.1))
    props = outcome_properties(result, MEASUREMENT, simulated=True, selected_baseline="TOWT")
    assert record_outcome(db, "I1", props) == "I1-outcome"
    record_outcome(db, "I1", props)  # idempotent
    row = db.execute(
        "MATCH (:Intervention {id: 'I1'})-[:VERIFIED_BY]->(o:Outcome) "
        "RETURN count(o) AS n, properties(o) AS p"
    ).single()
    assert row["n"] == 1
    stored = row["p"]
    assert stored["simulated"] is True and "TOWT" in stored["method"]
    assert stored["saved_kwh"] == pytest.approx(result.saved_kwh, rel=1e-6)
    assert set(stored) <= set(OUTCOME_CONTRACT)  # nothing outside the contract reaches the ledger
    assert stored["verdict"] == "verified" and stored["unit"] == "kWh_th"


def test_record_outcome_requires_the_intervention(scenario: Scenario) -> None:
    db = open_store(":memory:")
    result, _ = verify_savings(*scenario(0.1))
    props = outcome_properties(result, MEASUREMENT, simulated=False, selected_baseline="TOWT")
    with pytest.raises(LookupError):
        record_outcome(db, "missing", props)
    assert db.execute("MATCH (o:Outcome) RETURN count(o) AS n").single()["n"] == 0


def test_outcome_contract_is_complete_and_enforced(scenario: Scenario) -> None:
    result, _ = verify_savings(*scenario(0.1))
    props = outcome_properties(
        result, MEASUREMENT, simulated=True, selected_baseline="TOWT", true_saved_kwh=result.saved_kwh
    )
    required = {k for k, f in OUTCOME_CONTRACT.items() if not f.optional} - {"id"}
    assert required <= set(props) <= set(OUTCOME_CONTRACT)
    assert all(f.meaning.strip() for f in OUTCOME_CONTRACT.values())
    for name in ("saved_kwh", "ci_low", "ci_high", "baseline_kwh", "actual_kwh", "true_saved_kwh"):
        assert OUTCOME_CONTRACT[name].unit == "<unit>"
    assert props["baseline_start"] == "2016-01-01" and props["reporting_end"] == "2017-04-30"
    assert props["meter"] == "B1-M-CHW" and props["meter_kind"] == "chilledwater"
    with pytest.raises(ValueError, match="unknown"):
        check_outcome({**props, "saved_kwh_lo": 1.0})
    with pytest.raises(ValueError, match="missing"):
        check_outcome({k: v for k, v in props.items() if k != "verdict"})
    with pytest.raises(ValueError, match="does not match"):
        check_outcome({**props, "unit": "kWh"})
    with pytest.raises(ValueError, match="plant_kw_per_tr"):
        check_outcome({k: v for k, v in props.items() if k != "plant_kw_per_tr"})
    with pytest.raises(ValueError, match="verdict"):
        check_outcome({**props, "verdict": "great"})
    electric = outcome_properties(
        result, replace(MEASUREMENT, kind=MeterKind.ELECTRICITY), simulated=True, selected_baseline="TOWT"
    )
    assert electric["unit"] == "kWh" and "plant_kw_per_tr" not in electric
    assert electric["saved_kwh_elec"] == pytest.approx(result.saved_kwh, abs=0.1)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, Verdict.VERIFIED),
        ({"cv_rmse": 38.9}, Verdict.VERIFIED_NOT_G14_COMPLIANT),
        ({"nmbe": -12.0}, Verdict.VERIFIED_NOT_G14_COMPLIANT),
        ({"meets_g14_fsu": False, "fsu_68": 0.55}, Verdict.VERIFIED_NOT_G14_COMPLIANT),
        ({"ci_low": -5.0}, Verdict.INCONCLUSIVE),
        ({"ci_low": -50.0, "ci_high": -1.0, "saved_kwh": -20.0}, Verdict.INCREASED),
    ],
)
def test_verdict_rules(scenario: Scenario, change: dict[str, float | bool], expected: Verdict) -> None:
    result, _ = verify_savings(*scenario(0.1))
    decision, reason = verdict(replace(result, **change))  # pyright: ignore[reportArgumentType]
    assert decision is expected
    assert reason.endswith(".")
