"""Weather API responses become tidy hourly CSVs keyed by UTC time."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from barid.data.derive import nasa_power_csv, open_meteo_csv
from barid.data.registry import DataFile


def test_open_meteo_response_to_csv(tmp_path: Path) -> None:
    payload = {"hourly": {"time": ["2024-01-01T00:00", "2024-01-01T01:00"], "temperature_2m": [18.2, 17.9]}}
    (tmp_path / "om.json").write_text(json.dumps(payload))
    spec = DataFile(path="om.csv", method="derived", derive="open_meteo_csv", inputs=("om.json",))
    open_meteo_csv(tmp_path, spec)
    frame = pd.read_csv(tmp_path / "om.csv")
    assert list(frame.columns) == ["timestamp_utc", "temperature_2m"]
    assert frame["timestamp_utc"].iloc[0] == "2024-01-01 00:00:00+00:00"


def test_open_meteo_rejects_an_error_payload(tmp_path: Path) -> None:
    (tmp_path / "om.json").write_text(json.dumps({"error": True, "reason": "rate limited"}))
    spec = DataFile(path="om.csv", method="derived", inputs=("om.json",))
    with pytest.raises(ValueError, match="hourly"):
        open_meteo_csv(tmp_path, spec)
    assert not (tmp_path / "om.csv").exists()


def test_nasa_power_years_are_joined_and_fill_values_blanked(tmp_path: Path) -> None:
    for year, value in ((2025, 30.5), (2024, -999.0)):
        payload = {"properties": {"parameter": {"T2M": {f"{year}010100": value, f"{year}010101": 21.0}}}}
        (tmp_path / f"p{year}.json").write_text(json.dumps(payload))
    spec = DataFile(path="p.csv", method="derived", inputs=("p2025.json", "p2024.json"))
    nasa_power_csv(tmp_path, spec)
    frame = pd.read_csv(tmp_path / "p.csv", index_col="timestamp_utc")
    assert frame.index[0].startswith("2024-01-01 00:00") and frame.index.is_monotonic_increasing
    assert frame["T2M"].isna().tolist() == [True, False, False, False]
