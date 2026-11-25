"""The campus build pipeline and ``barid twin`` commands, on synthetic weather in a temp root."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from barid.store import open_store
from barid.stores.registry import BuildContext
from barid.twin import cli
from barid.twin.build import build_campus_store, prepare_weather
from barid.twin.era5 import Weather
from barid.twin.outputs import write_weather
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
