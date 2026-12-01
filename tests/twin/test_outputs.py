"""Parquet streams, weather round trip and the twin's reports."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.fdd.series import ParquetSource
from barid.twin.era5 import Weather
from barid.twin.outputs import calibration, ground_truth, read_weather, write_timeseries, write_weather
from barid.twin.reports import calibration_markdown, ground_truth_markdown
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import SimulationResult


def test_timeseries_are_long_form_and_readable_by_fdd(result: SimulationResult, tmp_path: Path) -> None:
    sizes = write_timeseries(result, tmp_path)
    write_weather(result.campus.weather_station.id, result.weather, tmp_path / "weather.parquet")
    assert sum(sizes.values()) < 15_000_000
    frame = pd.read_parquet(tmp_path / "meters.parquet")
    assert list(frame.columns) == ["timestamp", "stream_id", "value"]
    assert str(frame["timestamp"].dt.tz) == "Asia/Qatar"
    loaded = ParquetSource(tmp_path).load(["LH-M-CHW", "LH-AHU-1.FAN_STATUS", "WS-ERA5-DOHA.OAT"])
    assert loaded.shape == (len(result.index), 3)
    np.testing.assert_allclose(loaded["LH-M-CHW"].to_numpy(), result.streams["LH-M-CHW"], rtol=1e-6)
    table = pd.read_csv(tmp_path / "streams.csv")
    assert {"stream_id", "entity", "kind", "unit", "brick_class", "part_class"} <= set(table.columns)
    assert len(table) == len(result.streams) + 6


def test_weather_round_trip_is_stable(campus: CampusScenario, weather: Weather, tmp_path: Path) -> None:
    path = tmp_path / "weather.parquet"
    write_weather(campus.weather_station.id, weather, path)
    first = read_weather(path, campus.weather_station.id)
    write_weather(campus.weather_station.id, first, path)
    second = read_weather(path, campus.weather_station.id)
    assert first.index.equals(weather.index)
    np.testing.assert_allclose(first.t_out, weather.t_out, atol=0.01)
    np.testing.assert_array_equal(first.t_wb, second.t_wb)


def test_missing_weather_streams_are_reported(
    campus: CampusScenario, weather: Weather, tmp_path: Path
) -> None:
    path = tmp_path / "weather.parquet"
    write_weather(campus.weather_station.id, weather, path)
    with pytest.raises(ValueError, match="missing weather streams"):
        read_weather(path, "SOMEWHERE-ELSE")


def test_ground_truth_lists_every_scenario_with_its_impact(result: SimulationResult) -> None:
    truth = ground_truth(result)
    assert truth["simulated"] is True
    assert [s["id"] for s in truth["scenarios"]] == ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"]
    by_id = {s["id"]: s for s in truth["scenarios"]}
    assert by_id["S1"]["impact"]["chw_kwh_th"] > 0
    assert by_id["S3"]["impact"]["total_elec_kwh"] > 0
    fix = truth["interventions"][0]
    assert fix["savings"]["chw_kwh_th"] > 0
    assert len(fix["monthly_chw_savings_kwh_th"]) == 12
    markdown = ground_truth_markdown(truth)
    assert "Simulated data" in markdown and "S5" in markdown and "Intervention I1" in markdown


def test_calibration_without_reference(result: SimulationResult) -> None:
    calib = calibration(result, None)
    assert len(calib["buildings"]) == 4
    assert calib["campus"]["plant_seasonal_cop"] > 2.5
    assert "omitted" in calibration_markdown(calib)
