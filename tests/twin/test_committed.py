"""The committed campus artefacts: reproducible from the repository, and calibrated on ERA5."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.store import open_store
from barid.twin.era5 import ERA5_FILES, load_weather
from barid.twin.outputs import calibration, read_weather
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import simulate

REPO = Path(__file__).resolve().parents[2]
SERIES = REPO / "stores" / "timeseries" / "qa-doh-campus"
STORES = ("qa-doh-campus", "qa-doh-campus-2025")
ERA5 = [REPO / "data" / "raw" / name for name in ERA5_FILES]


def _last_day(series: Path) -> dt.date:
    stamps = pd.read_parquet(series / "meters.parquet", columns=["timestamp"])["timestamp"]
    return stamps.max().date()


@pytest.mark.skipif(not (SERIES / "weather.parquet").exists(), reason="campus streams not built")
def test_committed_meters_are_reproducible_from_committed_weather(campus: CampusScenario) -> None:
    horizon = _last_day(SERIES)
    weather = read_weather(SERIES / "weather.parquet", campus.weather_station.id)
    result = simulate(campus.until(horizon), weather.until(horizon), counterfactuals=False)
    meters = pd.read_parquet(SERIES / "meters.parquet")
    for stream, group in meters.groupby("stream_id", observed=True):
        np.testing.assert_allclose(
            group["value"].to_numpy(), result.streams[str(stream)], rtol=1e-6, atol=0.05
        )


@pytest.mark.parametrize("store", STORES)
def test_committed_bundle_covers_its_streams(store: str) -> None:
    """Each bundle holds one DayProfile per chilled-water meter and day of its own streams."""
    bundle, series = REPO / "stores" / f"{store}.rl", REPO / "stores" / "timeseries" / store
    if not bundle.exists() or not (series / "meters.parquet").exists():
        pytest.skip(f"{store} not built")
    days = (_last_day(series) - dt.date(2024, 1, 1)).days + 1
    db = open_store(bundle, read_only=True)
    counts = {
        r["label"]: r["n"]
        for r in db.execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n").fetchall()
    }
    db.close()
    assert counts["Building"] == 4 and counts["DayProfile"] == 12 * days


@pytest.mark.data
@pytest.mark.skipif(not all(p.exists() for p in ERA5), reason="ERA5 download (D005) not present")
def test_era5_calibration_lands_in_the_hot_climate_band(campus: CampusScenario) -> None:
    design = campus.until(campus.design_end)
    weather = load_weather(ERA5, design.start, design.end, design.site.tz)
    result = simulate(design, weather, counterfactuals=False)
    calib = calibration(result, None)["campus"]
    assert 120 <= calib["site_eui_kwh_per_m2_yr"] <= 350
    assert 150 <= calib["chw_kwh_th_per_m2_yr"] <= 400
    assert 3.0 <= calib["plant_seasonal_cop"] <= 5.5
    assert calib["plant_peak_tr"] <= calib["plant_capacity_tr"]
