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
    Calibration,
    Measurement,
    Verdict,
    calibrated_verdict,
    check_outcome,
    outcome_properties,
    record_outcome,
    verdict,
)
from barid.mv.plan import PLACEBO_CONFORMAL, UNIT, MVPlan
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


def _calibration(low: float, high: float, *, units: int = 63) -> Calibration:
    return Calibration(low, high, units, "campus air_unit, every hour", 92.1, "reports/mv/calibration/x.json")


@pytest.mark.parametrize(
    ("interval", "change", "expected", "words"),
    [
        ((5.0, 50.0), {}, Verdict.VERIFIED, "excludes zero and the baseline meets"),
        ((-5.0, 50.0), {}, Verdict.INCONCLUSIVE, "includes zero."),
        ((-5.0, 50.0), {"cv_rmse": 38.9}, Verdict.INCONCLUSIVE, "includes zero, and the baseline fails"),
        ((5.0, 50.0), {"cv_rmse": 38.9}, Verdict.INCONCLUSIVE, "excludes zero, but the baseline fails"),
        ((5.0, 50.0), {"nmbe": -12.0}, Verdict.INCONCLUSIVE, "NMBE -12.0 %"),
        ((-50.0, -5.0), {}, Verdict.INCREASED, "below zero"),
    ],
)
def test_a_calibrated_verdict_needs_its_interval_above_zero_and_a_g14_baseline(
    scenario: Scenario,
    interval: tuple[float, float],
    change: dict[str, float],
    expected: Verdict,
    words: str,
) -> None:
    result, _ = verify_savings(*scenario(0.1))
    result = replace(result, **change)  # pyright: ignore[reportArgumentType]
    decision, reason = calibrated_verdict(result, _calibration(*interval))
    assert decision is expected and words in reason
    assert calibrated_verdict(result, None)[0] is Verdict.INCONCLUSIVE  # no tested interval, no claim


def test_an_outcome_on_a_frozen_plan_carries_its_interval_and_evidence(scenario: Scenario) -> None:
    result, _ = verify_savings(*scenario(0.1))
    plan = MVPlan(
        intervention="I9",
        title="Standby",
        building="B1",
        meter="AHU-1-M-CHW",
        temperature="WS.OAT",
        baseline=MEASUREMENT.baseline,
        reporting=MEASUREMENT.reporting,
        option="B",
        role=UNIT,
        building_meter="B1-M-CHW",
        interval_method=PLACEBO_CONFORMAL,
    )
    cal = _calibration(0.6 * result.saved_kwh, 1.2 * result.saved_kwh)
    beside = {
        "meter": "B1-M-CHW",
        "saved_kwh": result.saved_kwh,
        "saved_pct": 4.0,
        "low_kwh": -1.0,
        "high_kwh": 2.0 * result.saved_kwh,
        "verdict": "inconclusive",
        "verdict_reason": "The 90 % calibrated interval includes zero.",
        "real_low_kwh": -5.0 * result.saved_kwh,
        "real_high_kwh": 3.0 * result.saved_kwh,
    }
    props = outcome_properties(
        result,
        replace(MEASUREMENT, meter=plan.meter),
        simulated=True,
        selected_baseline="TOWT",
        true_saved_kwh=0.65 * result.saved_kwh,
        plan=plan,
        plan_version=2,
        calibration=cal,
        beside=beside,
        real=Calibration(0.3 * result.saved_kwh, 2.0 * result.saved_kwh, 93, "BDG2", None, "r.json"),
    )
    assert props["verdict"] == calibrated_verdict(result, cal)[0]
    assert props["option"] == "B" and props["plan_version"] == 2 and props["plan_digest"] == plan.digest
    assert props["window"] == "every hour" and props["interval_method"] == PLACEBO_CONFORMAL
    assert props["ci_low_cal"] == round(cal.low_kwh, 1) and props["n_calibration"] == 63
    assert props["ci_low_cal_elec"] == pytest.approx(
        cal.low_kwh * props["plant_kw_per_tr"] / 3.516853, rel=1e-3
    )
    assert props["calibration_coverage_pct"] == 92.1 and props["calibration_set"] == plan.calibration
    assert props["whole_building_verdict"] == "inconclusive" and props["whole_building_meter"] == "B1-M-CHW"
    assert props["true_in_interval"] is True  # against the calibrated interval, not the in-year one
    assert props["real_includes_zero"] is False and props["n_real_calibration"] == 93
    assert props["ci_low_real"] == round(0.3 * result.saved_kwh, 1)
    assert props["whole_building_real_includes_zero"] is True
    assert props["whole_building_ci_high_real"] == round(3.0 * result.saved_kwh, 1)
    assert props["verdict"] == calibrated_verdict(result, cal)[0]  # the real-meter interval never decides
    assert not any(
        isinstance(v, str) and "QAR" in v for k, v in props.items() if k.startswith(("ci_", "whole"))
    )
    uncalibrated = outcome_properties(
        result,
        replace(MEASUREMENT, meter=plan.meter),
        simulated=True,
        selected_baseline="TOWT",
        plan=plan,
        calibration=cal,
        beside={**beside, "low_kwh": None, "high_kwh": None, "verdict_reason": "No calibrated interval."},
    )
    assert uncalibrated["whole_building_saved_kwh"] == round(result.saved_kwh, 1)
    assert (
        "whole_building_ci_low_cal" not in uncalibrated and "whole_building_ci_high_cal" not in uncalibrated
    )
    with pytest.raises(ValueError, match="calibrated interval above zero"):
        check_outcome({**props, "verdict": "verified", "ci_low_cal": -1.0})
    with pytest.raises(ValueError, match="calibrated interval above zero"):
        check_outcome({**props, "verdict": "verified", "baseline_meets_g14": False})
    bare = outcome_properties(
        result, MEASUREMENT, simulated=True, selected_baseline="TOWT", plan=plan, calibration=None
    )
    assert bare["verdict"] == "inconclusive" and "ci_low_cal" not in bare
