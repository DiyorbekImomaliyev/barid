"""The committed campus artefacts: reproducible from the repository, and calibrated on ERA5."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.store import open_store
from barid.twin.era5 import ERA5_FILE, load_weather
from barid.twin.outputs import calibration, read_weather
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import simulate

REPO = Path(__file__).resolve().parents[2]
SERIES = REPO / "stores" / "timeseries" / "qa-doh-campus"
BUNDLE = REPO / "stores" / "qa-doh-campus.rl"
ERA5 = REPO / "data" / "raw" / ERA5_FILE


@pytest.mark.skipif(not (SERIES / "weather.parquet").exists(), reason="campus streams not built")
def test_committed_meters_are_reproducible_from_committed_weather(campus: CampusScenario) -> None:
    weather = read_weather(SERIES / "weather.parquet", campus.weather_station.id)
    result = simulate(campus, weather, counterfactuals=False)
    meters = pd.read_parquet(SERIES / "meters.parquet")
    for stream, group in meters.groupby("stream_id", observed=True):
        np.testing.assert_allclose(
            group["value"].to_numpy(), result.streams[str(stream)], rtol=1e-6, atol=0.05
        )


@pytest.mark.skipif(not BUNDLE.exists(), reason="campus bundle not built")
def test_committed_bundle_opens_read_only() -> None:
    db = open_store(BUNDLE, read_only=True)
    counts = {
        r["label"]: r["n"]
        for r in db.execute("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS n").fetchall()
    }
    db.close()
    assert counts["Building"] == 4 and counts["DayProfile"] == 5 * 731


@pytest.mark.data
@pytest.mark.skipif(not ERA5.exists(), reason="ERA5 download (D005) not present")
def test_era5_calibration_lands_in_the_hot_climate_band(campus: CampusScenario) -> None:
    weather = load_weather(ERA5, campus.start, campus.end, campus.site.tz)
    result = simulate(campus, weather, counterfactuals=False)
    calib = calibration(result, None)["campus"]
    assert 120 <= calib["site_eui_kwh_per_m2_yr"] <= 350
    assert 150 <= calib["chw_kwh_th_per_m2_yr"] <= 400
    assert 3.0 <= calib["plant_seasonal_cop"] <= 5.5
    assert calib["plant_peak_tr"] <= calib["plant_capacity_tr"]
