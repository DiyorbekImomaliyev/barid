"""``barid fdd run`` against a store on disk and its Parquet series."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from barid.fdd.cli import app
from barid.fdd.evaluate import evaluate_lbnl
from barid.fdd.lbnl import SDAHU_DIR
from barid.fdd.lbnl_store import LBNL_STORE_ID, build_from_context, build_lbnl_store
from barid.store import open_store
from barid.stores.registry import STORES, BuildContext

RULE = "ahu_sat_high_cooling_saturated"
Frame = Callable[..., pd.DataFrame]
Writer = Callable[[pd.DataFrame, Path], Path]


def _faulty(frame: pd.DataFrame) -> pd.DataFrame:
    late = frame.index >= frame.index[0] + pd.Timedelta(hours=1)
    frame.loc[late, "ccv_cmd"] = 1.0
    frame.loc[late, "sat"] = frame["sat_sp"] + 3.5
    return frame


def _faults(store: Path) -> list[dict[str, object]]:
    db = open_store(store, read_only=True)
    rows = [
        dict(r) for r in db.execute("MATCH (f:Fault)-[:ON]->(e) RETURN f.id AS id, e.id AS eq").fetchall()
    ]
    db.close()
    return rows


def test_run_writes_faults_and_a_json_report(
    campus_folder: Path, tmp_path: Path, frame_factory: Frame, long_parquet: Writer
) -> None:
    series = tmp_path / "series"
    long_parquet(_faulty(frame_factory()).tz_convert("UTC").tz_localize(None), series)
    report = tmp_path / "faults.json"
    args = ["run", "--store", str(campus_folder), "--series", str(series), "--tz", "UTC", "--rule", RULE]
    dry = CliRunner().invoke(app, [*args, "--no-write"])
    assert dry.exit_code == 0, dry.output
    assert "not written" in dry.output
    assert _faults(campus_folder) == []

    result = CliRunner().invoke(app, [*args, "--scenario", "s1", "--output", str(report)])
    assert result.exit_code == 0, result.output
    (row,) = json.loads(report.read_text())
    assert row["rule_id"] == RULE and row["equipment_id"] == "A1" and row["status"] == "open"
    assert row["diagnosis"] == "cooling_capacity"
    assert _faults(campus_folder) == [{"id": row["id"], "eq": "A1"}]
    assert row["id"].startswith("s1:")


def test_run_reports_streams_the_series_lacks(
    campus_folder: Path, tmp_path: Path, frame_factory: Frame, long_parquet: Writer
) -> None:
    series = tmp_path / "series"
    long_parquet(frame_factory().drop(columns=["chws"]).tz_convert("UTC").tz_localize(None), series)
    result = CliRunner().invoke(
        app, ["run", "--store", str(campus_folder), "--series", str(series), "--rule", "ets_low_delta_t"]
    )
    assert result.exit_code == 0, result.output
    assert "no data" in result.output and "chws" in result.output


@pytest.mark.data
@pytest.mark.cli
@pytest.mark.skipif(not (SDAHU_DIR / "AHU_annual.csv").exists(), reason="LBNL SDAHU not downloaded")
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not on PATH")
def test_lbnl_store_bundle(tmp_path: Path) -> None:
    bundle = tmp_path / "lbnl-ahu.rl"
    counts = build_lbnl_store(bundle, evaluation=evaluate_lbnl(variants=("all_points",)))
    assert counts["points"] == 30 and counts["faults"] > 0
    db = open_store(bundle, read_only=True)
    scenarios = {r["s"] for r in db.execute("MATCH (f:Fault) RETURN DISTINCT f.scenario AS s").fetchall()}
    assert scenarios == {"fault_free", "sat_bias", "valve_stuck", "valve_leak", "damper_stuck"}
    assert (
        db.execute("MATCH (f:Fault) WHERE NOT (f)-[:SYMPTOM_IN]->(:Zone) RETURN count(f) AS n").single()["n"]
        == 0
    )
    db.close()


def test_registry_builds_lbnl_from_its_context(tmp_path: Path) -> None:
    spec = STORES[LBNL_STORE_ID]
    assert spec.load_builder() is build_from_context
    ctx = BuildContext(LBNL_STORE_ID, tmp_path, tmp_path / "work", tmp_path / "raw")
    with pytest.raises(FileNotFoundError, match="D004"):
        build_from_context(ctx)
