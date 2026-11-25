"""The campus build pipeline and ``barid twin`` commands, on synthetic weather in a temp root."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from barid.store import open_store
from barid.stores.registry import BuildContext
from barid.twin import cli
from barid.twin.build import (
    build_campus_store,
    prepare_weather,
    store_reports_dir,
    verify_campus_interventions,
    write_campus_interventions,
)
from barid.twin.era5 import Weather
from barid.twin.outputs import read_weather, write_weather
from barid.twin.scenario import CampusScenario


@pytest.fixture
def root(tmp_path: Path, campus: CampusScenario, weather: Weather) -> Path:
    """A repository root whose committed weather drivers are the synthetic weather."""
    write_weather(
        campus.weather_station.id, weather, tmp_path / "stores/timeseries/qa-doh-campus/weather.parquet"
    )
    return tmp_path


def test_prepare_weather_keeps_committed_drivers(root: Path, campus: CampusScenario) -> None:
    series = root / "stores/timeseries/qa-doh-campus"
    before = (series / "weather.parquet").stat().st_mtime_ns
    assert prepare_weather(campus, root / "data/raw", series) == series / "weather.parquet"
    assert (series / "weather.parquet").stat().st_mtime_ns == before


def test_prepare_weather_explains_what_is_missing(tmp_path: Path, campus: CampusScenario) -> None:
    with pytest.raises(FileNotFoundError, match="barid data fetch D005"):
        prepare_weather(campus, tmp_path / "data/raw", tmp_path / "series", force=True)


def test_prepare_weather_rebuilds_drivers_that_stop_short(
    tmp_path: Path, campus: CampusScenario, weather: Weather
) -> None:
    """A copy written for an earlier, shorter period is not taken for the whole period."""
    series = tmp_path / "series"
    write_weather(campus.weather_station.id, weather.until(dt.date(2025, 12, 31)), series / "weather.parquet")
    with pytest.raises(FileNotFoundError, match="does not cover the scenario period"):
        prepare_weather(campus, tmp_path / "data/raw", series)


def test_snapshot_store_is_the_full_run_cut_at_its_horizon(root: Path, campus: CampusScenario) -> None:
    ctx = BuildContext(
        store_id="qa-doh-campus-2025",
        root=root,
        work_dir=root / "stores/work/qa-doh-campus-2025",
        data_dir=root / "data/raw",
        params={"horizon": "2025-12-31"},
    )
    counts = build_campus_store(ctx)
    assert counts["DayProfile"] == 5 * 731
    last = pd.Timestamp("2025-12-31 23:00", tz=campus.site.tz)
    meters = pd.read_parquet(ctx.timeseries_dir / "meters.parquet")
    assert pd.DatetimeIndex(meters["timestamp"]).max() == last
    cut = read_weather(ctx.timeseries_dir / "weather.parquet", campus.weather_station.id)
    assert cut.index.max() == last
    shared = pd.read_parquet(root / "stores/timeseries/qa-doh-campus/weather.parquet")
    kept = pd.DataFrame(shared.loc[pd.DatetimeIndex(shared["timestamp"]) <= last].reset_index(drop=True))
    pd.testing.assert_frame_equal(pd.read_parquet(ctx.timeseries_dir / "weather.parquet"), kept)
    reports = store_reports_dir(ctx)
    assert reports == root / "stores/work/qa-doh-campus-2025-reports"
    assert (reports / "twin/campus_ground_truth.json").exists()
    assert not (root / "reports").exists()
    assert write_campus_interventions(ctx) == {"Intervention": 1}
    assert verify_campus_interventions(ctx) == {"Outcome": 1}
    assert (reports / "mv/campus_I1.json").exists()


def test_campus_builder_writes_streams_reports_and_graph(root: Path) -> None:
    ctx = BuildContext(
        store_id="qa-doh-campus", root=root, work_dir=root / "work", data_dir=root / "data/raw"
    )
    counts = build_campus_store(ctx)
    assert counts["Zone"] == 32 and counts["DayProfile"] == 5 * 1035
    assert {p.name for p in ctx.timeseries_dir.iterdir()} >= {
        "meters.parquet",
        "points.parquet",
        "streams.csv",
    }
    for name in ("campus_ground_truth", "campus_calibration"):
        assert (root / "reports/twin" / f"{name}.json").exists()
        assert (root / "reports/twin" / f"{name}.md").exists()
    db = open_store(ctx.work_dir, read_only=True)
    assert db.execute("MATCH (s:Site) RETURN count(s) AS n").fetchall() == [{"n": 1}]
    db.close()
    assert write_campus_interventions(ctx) == {"Intervention": 2}
    assert verify_campus_interventions(ctx) == {"Outcome": 2}
    assert {p.name for p in (root / "reports/mv").iterdir()} >= {"campus_I1.json", "campus_I2.json"}


def test_twin_commands(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: root)
    runner = CliRunner()
    weather = runner.invoke(cli.app, ["weather"])
    assert weather.exit_code == 0, weather.output
    assert "weather drivers" in weather.output
    simulated = runner.invoke(cli.app, ["simulate"])
    assert simulated.exit_code == 0, simulated.output
    assert "site EUI" in simulated.output
    assert (root / "stores/timeseries/qa-doh-campus/points.parquet").exists()
