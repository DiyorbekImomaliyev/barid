"""Synthetic hourly buildings with a known schedule and temperature response."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest


def synthetic_building(
    start: str, hours: int, *, seed: int, scale: float = 1.0, noise: float = 5.0
) -> pd.DataFrame:
    """An office: occupied 08-18 on weekdays, cooling above 18 degC, AR(1) noise."""
    rng = np.random.default_rng(seed)
    index = pd.date_range(start, periods=hours, freq="h")
    day_of_year = index.day_of_year.to_numpy()
    hour = index.hour.to_numpy()
    temperature = (
        25 + 10 * np.sin(2 * np.pi * (day_of_year - 100) / 365) + 5 * np.sin(2 * np.pi * (hour - 9) / 24)
    )
    occupied = (index.day_of_week < 5) & (hour >= 8) & (hour < 18)
    load = 40 + 60 * occupied + np.where(occupied, 6.0, 2.0) * np.maximum(temperature - 18, 0)
    shocks = rng.normal(0, noise, hours)
    ar = np.zeros(hours)
    for i in range(1, hours):
        ar[i] = 0.6 * ar[i - 1] + shocks[i]
    return pd.DataFrame({"temperature_c": temperature, "load_kwh": scale * (load + ar)}, index=index)


BuildingFactory = Callable[..., pd.DataFrame]


@pytest.fixture
def make_building() -> BuildingFactory:
    return synthetic_building


@pytest.fixture
def building_year() -> pd.DataFrame:
    return synthetic_building("2016-01-01", 24 * 366, seed=1)
