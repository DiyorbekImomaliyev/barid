"""Relate stores for the BDG2 federation clients: one store per client (ADR-001).

Each ``bdg2-<client>`` store holds what that client knows about itself: its site and weather
station (with climate aggregates computed from weather, never from load), its buildings,
their chilled-water meters and connections (the supplying plant is not in BDG2, so each
connection is an inferred placeholder ETS), and their typical days: one DayProfile per meter, month and
day type (workday, or weekend and holiday) of the profile year. A profile's ``shape`` is
the mean 24-hour load divided by the meter's training-year mean, so profiles compare
across meters (Eagle's unit defect included) and "days like this" vector search works
within a store. Typical days rather than every day keep each committed bundle near 1 MB
(a full year of daily profiles for Eagle alone is 10 MB, mostly incompressible floats).
Raw hourly series stay in Parquet beside the store (ADR-002), under
``data/processed/bdg2/clients/`` (gitignored, rebuilt from data/raw).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd
import relate

from barid.data.bdg2 import (
    CACHE_DIR,
    SITE_TIMEZONES,
    TRAIN_YEAR,
    Bdg2,
    ClientSpec,
    require_zenodo,
    unit_of,
)
from barid.features import calendar_frame, us_region
from barid.schema import DAY_PROFILE_DIM, Label, Rel
from barid.store import merge_nodes, merge_relationships, open_store, transaction

__all__ = ["PROFILE_YEAR", "StoreSummary", "build_client_store", "climate_summary", "series_path"]

PROFILE_YEAR = 2017
"""The year summarised as typical days (the federated test year)."""

_SEASONS = {
    12: "winter",
    1: "winter",
    2: "winter",
    3: "spring",
    4: "spring",
    5: "spring",
    6: "summer",
    7: "summer",
    8: "summer",
    9: "autumn",
    10: "autumn",
    11: "autumn",
}


@dataclass(frozen=True, slots=True)
class StoreSummary:
    client: str
    path: Path
    buildings: int
    meters: int
    day_profiles: int


def series_path(client: str, cache: Path = CACHE_DIR) -> Path:
    return cache / "clients" / f"{client}.parquet"


def site_id(site: str) -> str:
    return f"bdg2-{site.lower()}"


def climate_summary(weather: pd.DataFrame, year: int | None = TRAIN_YEAR) -> dict[str, float]:
    """Climate aggregates for the WeatherStation node, from one year's weather alone.

    The year is the federated training year, so nothing the store says about its climate,
    and so nothing in the clustering signature built from it, comes from the test year.
    ``year=None`` summarises every year in ``weather``, as the signature once did (both the
    training and the test year); the experiment report uses it to show what the change moved.

    CDD18 follows the data card: daily mean temperature minus 18 degC, floored at zero,
    summed and divided by the number of years.
    """
    if year is not None:
        weather = weather.loc[str(year)]
    t = pd.Series(weather["temperature_c"])
    daily = t.resample("D").mean()
    years = pd.DatetimeIndex(daily.index).year.nunique()
    summer = np.asarray(pd.DatetimeIndex(weather.index).month.isin([6, 7, 8]))
    dew = weather["dew_point_c"].to_numpy(dtype=float)
    return {
        "cdd18_per_year": round(float(np.clip(daily.to_numpy(dtype=float) - 18.0, 0, None).sum() / years), 1),
        "t_mean_c": round(float(np.nanmean(t.to_numpy(dtype=float))), 2),
        "t_jja_c": round(float(np.nanmean(t.to_numpy(dtype=float)[summer])), 2),
        "dew_jja_c": round(float(np.nanmean(dew[summer])), 2),
    }


def _typical_days(
    meter_id: str, building: str, series: pd.Series, scale: float, workday: pd.Series
) -> Iterator[dict[str, Any]]:
    """Mean 24-hour shape per month and day type, from complete days only."""
    in_year = np.asarray(pd.DatetimeIndex(series.index).year == PROFILE_YEAR)
    values = series.to_numpy(dtype=float)[in_year]
    stamps = pd.DatetimeIndex(series.index)[in_year]
    table = pd.DataFrame({"v": values, "day": stamps.normalize(), "hour": stamps.hour}).pivot_table(
        index="day", columns="hour", values="v", aggfunc="first"
    )
    days = table.reindex(columns=range(DAY_PROFILE_DIM)).dropna()
    days_index = pd.DatetimeIndex(days.index)
    kinds = np.where(workday.reindex(days_index).to_numpy(dtype=bool), "workday", "weekend_holiday")
    for key, group in days.groupby([days_index.month, kinds]):
        month, daytype = cast("tuple[int, str]", key)
        mean_day = group.to_numpy(dtype=float).mean(axis=0)
        first = dt.date(PROFILE_YEAR, int(month), 1)
        yield {
            "id": f"{meter_id}/{first:%Y-%m}/{daytype}",
            "meter": meter_id,
            "day": first,
            "kind": "monthly_typical",
            "daytype": str(daytype),
            "n_days": len(group),
            "kwh": round(float(mean_day.sum()), 3),
            "shape": [round(float(v), 5) for v in mean_day / scale],
            "building": building,
            "season": _SEASONS[int(month)],
        }


def _write_day_profiles(db: relate.Connection, rows: list[dict[str, Any]]) -> None:
    statement = (
        f"UNWIND $rows AS r MATCH (m:{Label.METER} {{id: r.meter}}) "
        f"MERGE (d:{Label.DAY_PROFILE} {{id: r.id}}) "
        "SET d.day = r.day, d.kwh = r.kwh, d.shape = vector(r.shape, 24, FLOAT32), d.kind = r.kind, "
        "d.daytype = r.daytype, d.n_days = r.n_days, d.building = r.building, d.season = r.season "
        f"MERGE (m)-[:{Rel.HAS_DAY}]->(d)"
    )
    for start in range(0, len(rows), 5_000):
        db.execute(statement, {"rows": rows[start : start + 5_000]}).consume()


def build_client_store(data: Bdg2, spec: ClientSpec, path: Path) -> StoreSummary:
    """Build (or refresh) the ``bdg2-<client>`` store at ``path`` and its Parquet series.

    Refuses BDG2 data that is not the CC BY 4.0 Zenodo release (:func:`require_zenodo`).
    """
    provenance = require_zenodo(data.root)
    meters = data.client_meters(spec)
    meta = data.metadata.loc[meters]
    weather = data.site_weather(spec.site)
    load = data.chilled_water[meters]
    target = series_path(spec.id)
    target.parent.mkdir(parents=True, exist_ok=True)
    load.to_parquet(target)
    scale = load.loc[str(TRAIN_YEAR)].mean()

    sid, station = site_id(spec.site), f"{site_id(spec.site)}-wx"
    first = meta.iloc[0]
    lat, lng = first["lat"], first["lng"]
    db = open_store(path)
    with transaction(db):
        merge_nodes(
            db,
            Label.SITE,
            [
                {
                    "id": sid,
                    "name": f"BDG2 {spec.site}",
                    "tz": SITE_TIMEZONES[spec.site],
                    "source": provenance.source,
                    "licence": provenance.licence,
                    "client": spec.id,
                    "climate": spec.climate,
                    **({"lat": float(lat), "lon": float(lng)} if pd.notna(lat) and pd.notna(lng) else {}),
                }
            ],
        )
        merge_nodes(
            db,
            Label.WEATHER_STATION,
            [
                {
                    "id": station,
                    "name": f"NOAA ISD station for BDG2 {spec.site}",
                    "source": "BDG2 weather (NOAA ISD)",
                    "climate_year": TRAIN_YEAR,
                    **climate_summary(weather),
                }
            ],
        )
        merge_relationships(
            db, Rel.NEAREST_STATION, Label.SITE, Label.WEATHER_STATION, [{"src": sid, "dst": station}]
        )
        merge_nodes(db, Label.BUILDING, (_building_row(b, row) for b, row in meta.iterrows()))
        merge_relationships(
            db, Rel.LOCATED_AT, Label.BUILDING, Label.SITE, ({"src": b, "dst": sid} for b in meters)
        )
        meter_rows = [_meter_row(b, spec.site, pd.Series(load[b]), float(scale[b]), target) for b in meters]
        merge_nodes(db, Label.METER, meter_rows)
        merge_relationships(
            db, Rel.METERS, Label.METER, Label.BUILDING, ({"src": f"{b}/chw", "dst": b} for b in meters)
        )
        merge_nodes(db, Label.ETS, (_connection_row(b) for b in meters))
        merge_relationships(
            db,
            Rel.SERVES_BUILDING,
            Label.ETS,
            Label.BUILDING,
            ({"src": f"{b}/chw-connection", "dst": b} for b in meters),
        )
        calendar = calendar_frame(pd.DatetimeIndex(weather.index), us_region(SITE_TIMEZONES[spec.site]))
        workday = pd.Series(
            calendar["is_workday"].groupby(pd.DatetimeIndex(weather.index).normalize()).first()
        )
        profiles = [
            row
            for b in meters
            for row in _typical_days(f"{b}/chw", b, pd.Series(load[b]), float(scale[b]), workday)
        ]
        _write_day_profiles(db, profiles)
    db.close()
    return StoreSummary(spec.id, path, len(meters), len(meters), len(profiles))


def _connection_row(building: str) -> dict[str, Any]:
    """The building's chilled-water connection, inferred from its chilled-water meter.

    BDG2 meters the chilled water a building takes but says nothing of the plant or loop that
    supplies it, so the connection is a placeholder (like the LBNL store's "not modelled" plant):
    it lets the cooling-source invariant hold without inventing plant topology.
    """
    return {
        "id": f"{building}/chw-connection",
        "name": "Chilled-water connection (inferred from the BDG2 meter; supplying plant not modelled)",
        "inferred": True,
    }


def _building_row(building: object, series: pd.Series) -> dict[str, Any]:
    row: dict[Any, Any] = series.to_dict()
    out: dict[str, Any] = {
        "id": str(building),
        "name": str(building).split("_", 2)[-1],
        "use_type": row["primaryspaceusage"] if isinstance(row["primaryspaceusage"], str) else "Other",
        "floor_area_m2": float(row["sqm"]),
        "source": "BDG2",
    }
    if isinstance(row["sub_primaryspaceusage"], str):
        out["sub_use_type"] = str(row["sub_primaryspaceusage"])
    if row["yearbuilt"] == row["yearbuilt"] and row["yearbuilt"] is not None:  # not NaN
        out["year_built"] = int(row["yearbuilt"])
    return out


def _meter_row(building: str, site: str, series: pd.Series, scale: float, parquet: Path) -> dict[str, Any]:
    return {
        "id": f"{building}/chw",
        "kind": "chilledwater",
        "unit": unit_of(site),
        "stream_id": building,
        "series": parquet.name,
        "train_mean": round(scale, 4),
        "coverage": round(float(series.notna().mean()), 4),
    }
