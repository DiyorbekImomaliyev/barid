"""Per-client training data for hourly chilled-water forecasting.

A row is one (meter, hour). Its features are the site's own weather, the site's calendar
and the building's static metadata; never past load, so a model can forecast for a building
it has never metered (the cold-start case). The target is the hourly load divided by the
meter's mean over the training year, which removes scale (and Eagle's unit defect) and makes
CV(RMSE) on the normalised scale identical to CV(RMSE) in the meter's own units.

Features are scaled with fixed physical constants rather than statistics pooled across
clients: pooled means and variances would themselves be a disclosure, and fixed constants
keep every client's inputs comparable without any exchange.

Storage is factorised to keep memory small: hour-level features (weather and calendar,
shared by every meter at a site) and meter-level features (static metadata) are kept apart
and joined only when a batch or a prediction needs them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid.features import (
    calendar_frame,
    cooling_degree_hours,
    humidity_ratio,
    lagged_temperatures,
    moist_air_enthalpy_kj_per_kg,
    thermal_memory,
    us_region,
)
from barid.federated.bdg2 import SITE_STATES, SITE_TIMEZONES, TEST_YEAR, TRAIN_YEAR, Bdg2, ClientSpec

__all__ = ["HOUR_FEATURES", "METER_FEATURES", "USE_GROUPS", "ClientData", "build_client_data", "use_group"]

F32 = npt.NDArray[np.float32]
F64 = npt.NDArray[np.float64]

USE_GROUPS = (
    "Education",
    "Office",
    "Lodging/residential",
    "Entertainment/public assembly",
    "Public services",
    "Other",
)
"""Primary-use categories with enough buildings to learn from; the rest fold into Other."""

HOUR_FEATURES = (
    "t",
    "dew",
    "w",
    "h",
    "cdh_18",
    "cdh_24",
    "t_lag_1",
    "t_lag_3",
    "t_lag_6",
    "t_lag_24",
    "t_mean_24h",
    "t_mean_72h",
    "hour_sin1",
    "hour_cos1",
    "hour_sin2",
    "hour_cos2",
    "dow_0",
    "dow_1",
    "dow_2",
    "dow_3",
    "dow_4",
    "dow_5",
    "dow_6",
    "holiday",
    "doy_sin",
    "doy_cos",
)
METER_FEATURES = (*(f"use_{i}" for i in range(len(USE_GROUPS))), "log_area")


def use_group(primary_use: object) -> str:
    text = str(primary_use) if isinstance(primary_use, str) else "Other"
    return text if text in USE_GROUPS else "Other"


def _temperature_scale(t: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    return (t - 20.0) / 10.0


def hour_features(weather: pd.DataFrame, region_tz: str, state: str | None) -> pd.DataFrame:
    """Weather and calendar features for each hour of :data:`~barid.federated.bdg2.SPAN`."""
    t = pd.Series(weather["temperature_c"])
    w = humidity_ratio(t, weather["rh_pct"])
    frame = pd.DataFrame(index=weather.index)
    frame["t"] = _temperature_scale(t)
    frame["dew"] = (weather["dew_point_c"] - 10.0) / 10.0
    frame["w"] = w * 100.0
    frame["h"] = (moist_air_enthalpy_kj_per_kg(t, w) - 50.0) / 30.0
    cdh = cooling_degree_hours(t, bases=(18.0, 24.0)) / 10.0
    frame[["cdh_18", "cdh_24"]] = cdh.to_numpy()
    frame[["t_lag_1", "t_lag_3", "t_lag_6", "t_lag_24"]] = _temperature_scale(
        lagged_temperatures(t)
    ).to_numpy()
    frame[["t_mean_24h", "t_mean_72h"]] = _temperature_scale(thermal_memory(t)).to_numpy()
    index = pd.DatetimeIndex(weather.index)
    hour = index.hour.to_numpy()
    for k in (1, 2):
        frame[f"hour_sin{k}"] = np.sin(2 * np.pi * k * hour / 24)
        frame[f"hour_cos{k}"] = np.cos(2 * np.pi * k * hour / 24)
    calendar = calendar_frame(index, us_region(region_tz, state))
    for d in range(7):
        frame[f"dow_{d}"] = (calendar["dow"] == d).astype(float).to_numpy()
    frame["holiday"] = calendar["is_holiday"].astype(float).to_numpy()
    doy = index.day_of_year.to_numpy()
    frame["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    frame["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    return frame.reindex(columns=list(HOUR_FEATURES))


def meter_features(metadata: pd.DataFrame, buildings: list[str]) -> F32:
    rows = metadata.loc[buildings]
    groups = rows["primaryspaceusage"].map(use_group)
    onehot = np.stack([(groups == g).to_numpy(dtype=np.float32) for g in USE_GROUPS], axis=1)
    log_area = (np.log10(rows["sqm"].to_numpy(dtype=float)) - 4.0).astype(np.float32)[:, None]
    return np.hstack([onehot, log_area]).astype(np.float32)


@dataclass(slots=True)
class Split:
    """One year of one client: hour features, normalised targets and the valid cells."""

    index: pd.DatetimeIndex
    hours: F32
    """(n_hours, n_hour_features); rows with missing weather are NaN."""
    y: F32
    """(n_hours, n_meters), load divided by the meter's training-year mean; NaN when missing."""
    cells: npt.NDArray[np.int64] = field(init=False)
    """(n_valid, 2) array of (hour, meter) pairs with a target and complete features."""

    def __post_init__(self) -> None:
        valid = np.isfinite(self.y) & np.isfinite(self.hours).all(axis=1)[:, None]
        self.cells = np.argwhere(valid).astype(np.int64)

    def restrict(self, mask: npt.NDArray[np.bool_]) -> Split:
        return Split(pd.DatetimeIndex(self.index[mask]), self.hours[mask], self.y[mask])


@dataclass(slots=True)
class ClientData:
    """Everything a client trains and is evaluated on. None of it leaves the client."""

    id: str
    meters: list[str]
    meter_x: F32
    scale: F64
    """Training-year mean load per meter, in the meter's units."""
    train: Split
    test: Split

    @property
    def n_samples(self) -> int:
        return int(self.train.cells.shape[0])

    def rows(self, split: Split, cells: npt.NDArray[np.int64]) -> tuple[F32, F32]:
        """Feature matrix and targets for the given (hour, meter) cells."""
        x = np.hstack([split.hours[cells[:, 0]], self.meter_x[cells[:, 1]]])
        return x, split.y[cells[:, 0], cells[:, 1]]

    def meter_rows(self, split: Split, meter: int) -> F32:
        """Features for every hour of ``split`` for one meter (NaN rows where weather is missing)."""
        return np.hstack(
            [split.hours, np.broadcast_to(self.meter_x[meter], (split.hours.shape[0], self.meter_x.shape[1]))]
        )

    def holdout(self, last_months: int) -> ClientData:
        """Train on the training year minus its last months; validate on those months."""
        cut = self.train.index[-1] - pd.DateOffset(months=last_months)
        early = np.asarray(self.train.index <= cut)
        return ClientData(
            self.id,
            self.meters,
            self.meter_x,
            self.scale,
            self.train.restrict(early),
            self.train.restrict(~early),
        )


def build_client_data(data: Bdg2, spec: ClientSpec) -> ClientData:
    """Assemble one client's features and normalised targets from BDG2."""
    meters = data.client_meters(spec)
    hours = hour_features(data.site_weather(spec.site), SITE_TIMEZONES[spec.site], SITE_STATES.get(spec.site))
    load = data.chilled_water[meters]
    scale = load.loc[str(TRAIN_YEAR)].mean().to_numpy(dtype=float)
    normalised = (load / scale).astype(np.float32)

    def split(year: int) -> Split:
        rows = np.asarray(pd.DatetimeIndex(hours.index).year == year)
        return Split(
            pd.DatetimeIndex(hours.index[rows]),
            hours.to_numpy(dtype=np.float32)[rows],
            normalised.to_numpy(dtype=np.float32)[rows],
        )

    return ClientData(
        id=spec.id,
        meters=meters,
        meter_x=meter_features(data.metadata, meters),
        scale=scale,
        train=split(TRAIN_YEAR),
        test=split(TEST_YEAR),
    )
