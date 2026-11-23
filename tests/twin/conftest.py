"""Shared fixtures: the campus simulated once on synthetic Doha-like weather.

Synthetic weather keeps these tests independent of data/raw and fast; the data-marked tests
in test_calibration.py run the same code on the real ERA5 drivers.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.store import open_store, transaction
from barid.twin.campus import build_graph
from barid.twin.era5 import Weather, weather_from_frame
from barid.twin.scenario import CampusScenario, load_scenario
from barid.twin.simulate import SimulationResult, simulate


def synthetic_weather(campus: CampusScenario) -> Weather:
    """Hot-humid weather with a seasonal and a daily cycle, on the campus's local hours."""
    index = pd.date_range(
        pd.Timestamp(campus.start, tz=campus.site.tz),
        pd.Timestamp(campus.end, tz=campus.site.tz) + pd.Timedelta(hours=23),
        freq="h",
    )
    day = index.day_of_year.to_numpy(dtype=float)
    hour = index.hour.to_numpy(dtype=float)
    season = -np.cos(2 * np.pi * (day - 15) / 365.25)
    t_out = 29.0 + 8.0 * season + 5.0 * np.sin(2 * np.pi * (hour - 9) / 24)
    t_dew = 17.0 + 6.0 * season
    ghi = np.clip(950.0 * np.sin(np.pi * (hour - 5.5) / 13.0), 0.0, None) * (0.85 + 0.1 * season)
    return weather_from_frame(index, t_out, t_dew, ghi, np.full(len(index), 100_800.0))


@pytest.fixture(scope="session")
def campus() -> CampusScenario:
    return load_scenario()


@pytest.fixture(scope="session")
def weather(campus: CampusScenario) -> Weather:
    return synthetic_weather(campus)


@pytest.fixture(scope="session")
def result(campus: CampusScenario, weather: Weather) -> SimulationResult:
    return simulate(campus, weather)


@pytest.fixture(scope="session")
def campus_store(result: SimulationResult, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("campus") / "store"
    db = open_store(path)
    with transaction(db):
        build_graph(db, result)
    db.close()
    return path
