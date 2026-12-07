"""Verifying a planted saving end to end: plan, TOWT, interval, truth, Outcome, report."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from barid.mv.campus import chart, markdown, read_series, self_checks, verify
from barid.mv.cli import app
from barid.mv.outcome import Verdict
from barid.mv.plan import (
    CANDIDATES,
    HOTEL_CANDIDATES,
    SENSITIVITY,
    Candidate,
    Hours,
    Window,
    campus_modes,
    plan_from_scenario,
)
from barid.store import open_store

SCENARIO = """
weather_station: {id: WS-TEST}
interventions:
  - id: I9
    title: Standby for empty rooms
    building: B1
    mv:
      baseline: [2024-01-01, 2024-12-31]
      reporting: [2025-01-01, 2025-06-30]
      meter: B1-M-CHW
"""


@pytest.fixture
def campus(make_building: Callable[..., pd.DataFrame], tmp_path: Path) -> tuple[Path, Path, Path]:
    frame = make_building("2024-01-01", 24 * (366 + 181), seed=4, noise=3.0)
    withheld = frame["load_kwh"]
    actual = withheld.where(frame.index < "2025-01-01", withheld * 0.85)
    series = pd.DataFrame({"B1-M-CHW": actual, "WS-TEST.OAT": frame["temperature_c"]})
    series.index.name = "timestamp"
    counterfactual = pd.DataFrame({"B1-M-CHW": withheld, "WS-TEST.OAT": frame["temperature_c"]})
    counterfactual.index.name = "timestamp"
    paths = tmp_path / "scenario.yaml", tmp_path / "series.parquet", tmp_path / "cf.csv"
    paths[0].write_text(SCENARIO)
    series.reset_index().to_parquet(paths[1])
    counterfactual.to_csv(paths[2])
    return paths


def test_verify_recovers_the_planted_saving(campus: tuple[Path, Path, Path]) -> None:
    scenario, series, counterfactual = campus
    plan = plan_from_scenario(scenario, "I9")
    assert plan.temperature == "WS-TEST.OAT"
    v = verify(read_series(series), plan, counterfactual=read_series(counterfactual))
    assert v.true_saved_kwh is not None
    assert v.result.saved_pct == pytest.approx(15.0, abs=1.5)
    assert v.truth_in_interval
    out = v.as_dict(simulated=True)
    assert out["simulated"] is True
    assert out["baseline_meets_g14"]
    assert abs(out["error_vs_truth_pct"]) < 10
    assert list(v.daily.columns) == ["baseline_kwh", "actual_kwh"]
    assert set(v.weekly["period"]) == {"baseline", "reporting"}
    assert "Simulated data" in markdown(v, simulated=True)
    assert "<svg" in chart(v, simulated=True)
    with pytest.raises(LookupError):
        plan_from_scenario(scenario, "I0")


def test_cli_records_the_outcome(campus: tuple[Path, Path, Path], tmp_path: Path) -> None:
    scenario, series, counterfactual = campus
    store = tmp_path / "store"
    db = open_store(store)
    db.execute("CREATE (:Intervention {id: 'I9', action: 'standby', status: 'applied'})").consume()
    db.close()
    out = tmp_path / "reports"
    args = [
        "verify",
        "--intervention",
        "I9",
        "--plan",
        "scenario",
        "--store",
        str(store),
        "--series",
        str(series),
    ]
    args += ["--counterfactual", str(counterfactual), "--scenario", str(scenario), "--out", str(out)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    report = json.loads((out / "campus_I9.json").read_text())
    assert report["true_in_interval"] is True
    assert (out / "campus_I9.svg").exists()
    assert (out / "campus_I9_daily.csv").read_text().startswith("day,baseline_kwh,actual_kwh")
    db = open_store(store, read_only=True)
    rows = db.execute(
        "MATCH (:Intervention {id: 'I9'})-[:VERIFIED_BY]->(o:Outcome) "
        "RETURN o.simulated AS sim, o.saved_kwh AS kwh, properties(o) AS p"
    ).fetchall()
    db.close()
    assert rows[0]["sim"] is True
    assert rows[0]["kwh"] > 0
    stored = rows[0]["p"]
    assert stored["meter_kind"] == "chilledwater" and stored["unit"] == "kWh_th"  # from the -M-CHW suffix
    assert stored["plant_kw_per_tr"] == 0.9
    assert stored["verdict"] in {"verified", "verified_not_g14_compliant"}
    assert stored == report["outcome"] | {"id": "I9-outcome"}
    missing = CliRunner().invoke(
        app, [*args[:5], "--series", str(tmp_path / "none.parquet"), "--scenario", str(scenario)]
    )
    assert missing.exit_code == 1


def test_campus_modes_follow_the_gulf_calendar() -> None:
    scenario = {
        "academic_terms": [
            {"start": "2025-01-12", "end": "2025-05-22", "kind": "regular"},
            {"start": "2025-06-01", "end": "2025-07-24", "kind": "summer"},
        ],
        "eid_closure_offsets": {"eid_al_fitr": [-2, 5]},
    }
    days = ["2025-01-05", "2025-01-13", "2025-01-17", "2025-03-04", "2025-03-28", "2025-04-03", "2025-06-02"]
    index = pd.DatetimeIndex([f"{d} 10:00" for d in days]).tz_localize("Asia/Qatar")
    modes = list(campus_modes(index, scenario))
    # Sunday break, Monday in term, Friday weekend, Ramadan in term, Eid closure (Fitr 30 Mar 2025, -2 days),
    # still closed on day +4, summer term.
    assert modes == ["break", "regular_term", "closed", "ramadan_term", "closed", "closed", "summer_term"]


def test_candidates_are_selected_by_baseline_fit(campus: tuple[Path, Path, Path]) -> None:
    scenario, series, _ = campus
    plan = plan_from_scenario(scenario, "I9")

    def modes(index: pd.DatetimeIndex) -> np.ndarray[Any, np.dtype[np.object_]]:
        return np.where(index.day_of_week < 5, "weekday", "closed").astype(object)

    v = verify(read_series(series), plan, modes=modes, candidates=CANDIDATES)
    assert np.min(v.daily["baseline_kwh"].to_numpy(dtype=float)) >= 0.0
    assert np.min(v.weekly["baseline_kwh"].to_numpy(dtype=float)) >= 0.0
    assert set(v.candidates) == {"Time-of-week TOWT", "Calendar-aware TOWT"}  # no humidity stream
    assert v.selected == min(v.candidates, key=lambda k: v.candidates[k].cv_rmse)
    assert v.as_dict(simulated=True)["selected_baseline"] == v.selected
    assert "(recorded)" in markdown(v, simulated=True)


def test_sensitivity_variants_are_reported_never_recorded(campus: tuple[Path, Path, Path]) -> None:
    scenario, series, counterfactual = campus
    plan = plan_from_scenario(scenario, "I9")
    variant = Candidate("Same model, not selectable", selectable=False)
    v = verify(
        read_series(series),
        plan,
        candidates=(*CANDIDATES[:1], variant, *SENSITIVITY),  # no humidity or wet-bulb stream here
        counterfactual=read_series(counterfactual),
    )
    assert v.selected == CANDIDATES[0].name
    assert set(v.sensitivity) == {variant.name}
    assert v.as_dict(simulated=True)["sensitivity"][variant.name]["saved_kwh"] > 0
    text = markdown(v, simulated=True)
    assert "How far to trust this" in text
    assert "not fixed blind" in text


REPORTS = Path(__file__).resolve().parents[2] / "reports" / "mv"


@pytest.mark.parametrize(
    ("intervention", "meter", "option", "window", "beside"),
    [
        ("I1", "LH-AHU-2-M-CHW", "B", "break 07:00-15:00, ramadan 09:00-14:00, term 06:00-20:30", "LH-M-CHW"),
        ("I2", "LH-M-CHW", "C", "break 07:00-15:00", None),
    ],
)
def test_the_committed_campus_reports_follow_their_frozen_plans(
    intervention: str, meter: str, option: str, window: str, beside: str | None
) -> None:
    """Each fix measured where and when it acts, with a verdict its calibrated interval earns."""
    report = json.loads((REPORTS / f"campus_{intervention}.json").read_text())
    plan, head, o = report["plan"], report["headline"], report["outcome"]
    assert (plan["meter"], plan["option"], plan["window_key"], plan["version"]) == (meter, option, window, 1)
    assert plan["interval_method"] == o["interval_method"] == "placebo_conformal"
    assert (o["meter"], o["window"], o["plan_digest"]) == (meter, window, plan["digest"])
    excludes_zero = head["low_kwh"] > 0 or head["high_kwh"] < 0
    meets = excludes_zero and o["baseline_meets_g14"] and head["low_kwh"] > 0
    expected = str(Verdict.VERIFIED if meets else Verdict.INCONCLUSIVE)
    assert head["verdict"] == o["verdict"] == expected
    assert (o["ci_low_cal"], o["ci_high_cal"]) == (head["low_kwh"], head["high_kwh"])
    assert o["calibration_coverage_pct"] is not None and o["n_calibration"] >= 19
    assert (
        o["real_includes_zero"] == (o["ci_low_real"] <= 0 <= o["ci_high_real"])
        and o["n_real_calibration"] > 0
    )
    assert report["self_checks"] == {"truth_in_interval": True, "sign": True, "window": True, "unit": True}
    assert report["simulated"] is True and o["simulated"] is True
    if beside is None:
        assert report.get("beside") is None and "whole_building_meter" not in o
    else:
        assert report["beside"]["meter"] == o["whole_building_meter"] == beside
        assert report["beside"]["verdict"] == o["whole_building_verdict"]
        assert o["whole_building_real_includes_zero"] is True  # on real meters the building shows nothing
    text = (REPORTS / f"campus_{intervention}.md").read_text()
    assert "QAR" not in text and "Simulated data" in text and f"`{head['verdict']}`" in text


def test_the_committed_hotel_report_measures_the_pool_cover_where_it_acts() -> None:
    """I3 on the pool hall unit's meter, with the hotel's own placebo units; the building meter has none."""
    report = json.loads((REPORTS / "hotel_I3.json").read_text())
    plan, head, o = report["plan"], report["headline"], report["outcome"]
    assert (plan["meter"], plan["option"], plan["twin"], plan["window_key"]) == (
        "HTL-AHU-POOL-M-CHW",
        "B",
        "hotel",
        "every hour",
    )
    assert plan["candidates"] == [c.name for c in HOTEL_CANDIDATES]
    assert o["calibration_set"] == (
        "hotel air_unit placebo units, every hour, every day, its own weather years left out"
    )
    assert (o["ci_low_cal"], o["ci_high_cal"]) == (head["low_kwh"], head["high_kwh"])
    excludes_zero = head["low_kwh"] > 0 or head["high_kwh"] < 0
    expected = Verdict.VERIFIED if excludes_zero and o["baseline_meets_g14"] else Verdict.INCONCLUSIVE
    assert head["verdict"] == o["verdict"] == str(expected)
    assert report["self_checks"]["truth_in_interval"] is True and report["self_checks"]["sign"] is True
    side = report["beside"]
    assert side["meter"] == o["whole_building_meter"] == "HTL-M-CHW"
    assert side["low_kwh"] is None and "whole_building_ci_low_cal" not in o
    assert o["whole_building_verdict"] == str(Verdict.INCONCLUSIVE)
    assert side["self_checks"]["truth_in_interval"] is None
    text = (REPORTS / "hotel_I3.md").read_text()
    assert (
        "Simulated data. The hotel" in text and "hotel_I3.svg" in text and "campus" not in text.split("##")[0]
    )
    assert "`HTL-M-CHW` has no calibrated interval" in text


def test_a_windowed_saving_sums_only_the_hours_the_fix_acts_in(campus: tuple[Path, Path, Path]) -> None:
    scenario, series, counterfactual = campus
    whole_plan = plan_from_scenario(scenario, "I9")
    plan = replace(whole_plan, meter_kind="chilledwater", window=Window((Hours("term", 480, 1080),)))

    def day_types(index: pd.DatetimeIndex) -> np.ndarray[Any, np.dtype[np.object_]]:
        return np.where(index.day_of_week < 5, "term", "closed").astype(object)

    frame, cf = read_series(series), read_series(counterfactual)
    whole = verify(frame, whole_plan, counterfactual=cf)
    v = verify(frame, plan, day_types=day_types, counterfactual=cf)
    hours = pd.date_range("2025-01-01", "2025-06-30 23:00", freq="h")
    inside = (hours.day_of_week < 5) & (hours.hour >= 8) & (hours.hour < 18)
    assert v.result.n_reporting == int(np.count_nonzero(inside))
    assert v.true_saved_kwh is not None and whole.true_saved_kwh is not None
    assert 0 < v.true_saved_kwh < whole.true_saved_kwh  # the truth is summed over the same hours
    assert v.result.saved_pct == pytest.approx(15.0, abs=2.0)
    assert self_checks(v) == {"truth_in_interval": True, "sign": True, "window": True, "unit": True}
    with pytest.raises(ValueError, match="needs the calendar"):
        verify(frame, plan)
