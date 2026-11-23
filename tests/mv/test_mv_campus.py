"""Verifying a planted saving end to end: plan, TOWT, interval, truth, Outcome, report."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from barid.mv.campus import chart, markdown, plan_from_scenario, read_series, verify
from barid.mv.cli import app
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
    args = ["verify", "--store", str(store), "--intervention", "I9", "--series", str(series)]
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
        "RETURN o.simulated AS sim, o.saved_kwh AS kwh"
    ).fetchall()
    db.close()
    assert rows[0]["sim"] is True
    assert rows[0]["kwh"] > 0
    missing = CliRunner().invoke(
        app, [*args[:5], "--series", str(tmp_path / "none.parquet"), "--scenario", str(scenario)]
    )
    assert missing.exit_code == 1
