"""Tiny synthetic federation clients: fast to train, with a known signal."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from barid.federated.dataset import ClientData, Split
from barid.federated.model import MLPConfig
from barid.federated.strategies import FedConfig

N_HOUR_FEATURES = 3
N_METER_FEATURES = 2


def synthetic_client(
    client_id: str, *, seed: int, n_meters: int = 3, days: int = 21, slope: float = 1.0
) -> ClientData:
    """Load = 1 + slope * temperature-like feature * meter size, plus noise, on two short years."""
    rng = np.random.default_rng(seed)
    meter_x = np.column_stack([np.ones(n_meters), rng.uniform(-0.5, 0.5, n_meters)]).astype(np.float32)

    def split(start: str) -> Split:
        index = pd.date_range(start, periods=24 * days, freq="h")
        hour = index.hour.to_numpy()
        t = np.sin(2 * np.pi * (hour - 9) / 24) + rng.normal(0, 0.2, index.size)
        hours = np.column_stack([t, np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24)])
        y = (
            1.0
            + slope * 0.3 * t[:, None] * (1 + meter_x[None, :, 1])
            + rng.normal(0, 0.05, (index.size, n_meters))
        )
        hours = hours.astype(np.float32)
        y = y.astype(np.float32)
        hours[5] = np.nan  # a missing-weather hour
        y[7, 0] = np.nan  # a missing reading
        return Split(index, hours, y)

    return ClientData(
        id=client_id,
        meters=[f"{client_id}_m{j}" for j in range(n_meters)],
        meter_x=meter_x,
        scale=np.ones(n_meters),
        train=split("2016-03-01"),
        test=split("2017-03-01"),
    )


@pytest.fixture(scope="session")
def make_client() -> Callable[..., ClientData]:
    return synthetic_client


@pytest.fixture
def clients() -> list[ClientData]:
    return [
        synthetic_client("a", seed=1, slope=1.0),
        synthetic_client("b", seed=2, slope=1.2, n_meters=4),
        synthetic_client("c", seed=3, slope=-0.5),
    ]


@pytest.fixture
def fed_config() -> FedConfig:
    return FedConfig(rounds=6, local_steps=10, fine_tune_steps=20, mlp=MLPConfig(hidden=(8,), batch_size=64))
