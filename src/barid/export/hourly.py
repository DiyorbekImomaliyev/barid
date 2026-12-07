"""The recent hourly readings the explorer shows at the app time.

ADR-002 keeps raw series out of the graph: the twin writes its hourly streams as long-form
Parquet beside the store (``stores/timeseries/<store id>/``). The explorer's 3D values, its
inspector and its connections read one hour of a few streams, so the bundle carries only
those streams for the last ``days`` days of the store, as one wide table: a start instant, an
hourly step and one list per stream (``null`` for an hour without a reading). The weather
station's outdoor air temperature and humidity come along when its streams are beside the store.

A hotel also writes each guest room's streams (``rooms.parquet``); the bundle carries their air
temperature and humidity for the last few days only (:func:`room_readings`), in the same shape.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from typing import cast
from zoneinfo import ZoneInfo

import pandas as pd
import relate

from barid.export.wire import ExportError, JsonValue
from barid.schema import Label, Rel

__all__ = [
    "HOURLY_DAYS",
    "OCCUPANCY_SUFFIX",
    "POINT_SUFFIXES",
    "ROOM_DAYS",
    "ROOM_SUFFIXES",
    "WEATHER_SUFFIXES",
    "hourly_readings",
    "room_readings",
]

HOURLY_DAYS = 31
"""Days of hourly readings in the bundle, to the store's last day of data: a month view of them is whole."""

POINT_SUFFIXES = (".ZN_T", ".ZN_SP", ".FAN_STATUS", ".SAT", ".SAT_SP", ".CHWS_T", ".CHWR_T")
"""Room-group air temperature and setpoint; each air unit's fan status, supply air temperature and its
target; each cooling station's chilled-water supply and return: the readings behind a finding's lanes."""

WEATHER_SUFFIXES = (".OAT", ".OA_RH")
"""The weather station's outdoor air temperature and relative humidity (``weather.parquet``): what a
room or a unit is read against, so a chart can show the weather beside it."""

ROOM_DAYS = 3
"""Days of guest-room readings in a hotel's bundle: what its open cards' rooms showed last."""

ROOM_SUFFIXES = (".ZN_T", ".ZN_RH")
OCCUPANCY_SUFFIX = ".OCC"
"""A guest room's occupancy sensor, written per room as change-of-value rows; the bundle carries the
share of each hour it read occupied, named after the room's zone like the other room streams."""
"""A guest room's air temperature and relative humidity."""

_FILES = ("points.parquet", "meters.parquet")
_WEATHER = "weather.parquet"
_ROOMS = "rooms.parquet"
_EVENTS = "room_events.parquet"

_SITE_TZ = f"MATCH (s:`{Label.SITE}`) RETURN s.tz AS tz ORDER BY tz LIMIT 1"
_GUEST_ROOMS = (
    f"MATCH (z:`{Label.ZONE}`)-[:`{Rel.HAS_ROOM}`]->(r:`{Label.GUEST_ROOM}`) "
    "RETURN z.id AS zone, r.id AS room ORDER BY zone, room LIMIT 10000"
)
# Each building's own chilled-water meter (what its cooling station draws in the hour) and each air
# unit's (what its coil draws): the cooling a finding on a building or a unit is read against.
_CHW_METERS = (
    f"MATCH (m:`{Label.METER}` {{kind: 'chilledwater'}})-[:`{Rel.METERS}`]->(t) "
    f"WHERE t:`{Label.BUILDING}` OR t:`{Label.AHU}` RETURN m.id AS id ORDER BY id LIMIT 1000"
)


def _value(v: float) -> JsonValue:
    """One decimal, written as an integer when it is one (fan status, whole-degree setpoints)."""
    if math.isnan(v):
        return None
    rounded = round(v, 1)
    return int(rounded) if rounded.is_integer() else rounded


def hourly_readings(
    db: relate.Connection, folder: Path, end: dt.date, days: int = HOURLY_DAYS
) -> dict[str, JsonValue]:
    """The streams the explorer reads, hour by hour, for the ``days`` local days ending on ``end``.

    Hour ``i`` covers ``start + i`` to ``start + i + 1`` hours, local time of the site.
    """
    missing = [name for name in _FILES if not (folder / name).is_file()]
    if missing:
        msg = f"{folder}: no {', '.join(missing)} beside the store"
        raise ExportError(msg)
    meters = {str(row["id"]) for row in db.execute(_CHW_METERS).fetchall()}
    start, hours = _hours(db, end, days)
    frame = _read([folder / name for name in _FILES], hours)
    wanted = frame["stream_id"].isin(sorted(meters)) | frame["stream_id"].str.endswith(POINT_SUFFIXES)
    parts = [frame.loc[wanted]]
    if (folder / _WEATHER).is_file():
        weather = _read([folder / _WEATHER], hours)
        parts.append(weather.loc[weather["stream_id"].str.endswith(WEATHER_SUFFIXES)])
    return _table(pd.concat(parts, ignore_index=True), start, hours)


def room_readings(
    db: relate.Connection, folder: Path, end: dt.date, days: int = ROOM_DAYS
) -> dict[str, JsonValue] | None:
    """Each guest room's air temperature and humidity, hour by hour, for the ``days`` local days
    ending on ``end``, keyed ``<zone id>.ZN_T`` and ``<zone id>.ZN_RH``, and where the room's
    occupancy sensor is recorded the share of each hour it read occupied (``<zone id>.OCC``, 0 to
    1); None for a store without guest-room streams beside it."""
    zone_of = {str(row["room"]): str(row["zone"]) for row in db.execute(_GUEST_ROOMS).fetchall()}
    if not zone_of or not (folder / _ROOMS).is_file():
        return None
    start, hours = _hours(db, end, days)
    frame = _read([folder / _ROOMS], hours)
    streams = [zone + suffix for zone in sorted(set(zone_of.values())) for suffix in ROOM_SUFFIXES]
    table = _table(frame.loc[frame["stream_id"].isin(streams)], start, hours)
    if (folder / _EVENTS).is_file():
        cast("dict[str, JsonValue]", table["streams"]).update(_occupancy(folder / _EVENTS, zone_of, hours))
    return table


def _occupancy(path: Path, zone_of: dict[str, str], hours: pd.DatetimeIndex) -> dict[str, JsonValue]:
    """The share of each hour every room's occupancy sensor read occupied, by ``<zone id>.OCC``.

    The sensor is stored as change-of-value rows on a 10-minute clock, so each value is carried
    forward to the next change; a room with no row before an hour has no value for it (None).
    """
    events = pd.read_parquet(path, filters=[("timestamp", "<", hours[-1] + pd.Timedelta(hours=1))])
    events["stream_id"] = events["stream_id"].astype(str)
    events = events.loc[events["stream_id"].str.endswith(OCCUPANCY_SUFFIX)]
    if events.empty:
        return {}
    events["timestamp"] = events["timestamp"].dt.tz_convert(hours.tz)
    states = events.pivot_table(index="timestamp", columns="stream_id", values="value", aggfunc="last")
    grid = pd.date_range(hours[0], hours[-1] + pd.Timedelta(minutes=50), freq="10min")
    carried = states.reindex(states.index.union(grid)).ffill().reindex(grid)
    share = carried.groupby(carried.index.floor("h")).mean().reindex(hours)
    out: dict[str, JsonValue] = {}
    for stream in sorted(share.columns):
        zone = zone_of.get(str(stream).removesuffix(OCCUPANCY_SUFFIX))
        if zone is not None:
            out[zone + OCCUPANCY_SUFFIX] = [_value(float(v)) for v in share[stream].tolist()]
    return out


def _hours(db: relate.Connection, end: dt.date, days: int) -> tuple[dt.datetime, pd.DatetimeIndex]:
    """The first hour and every hour of the ``days`` local days of the site ending on ``end``."""
    tz_row = db.execute(_SITE_TZ).fetchall()
    tz = ZoneInfo(str(tz_row[0]["tz"]) if tz_row and tz_row[0]["tz"] else "UTC")
    start = dt.datetime.combine(end - dt.timedelta(days=days - 1), dt.time(), tzinfo=tz)
    return start, pd.date_range(start, periods=days * 24, freq="h")


def _read(paths: list[Path], hours: pd.DatetimeIndex) -> pd.DataFrame:
    window = [("timestamp", ">=", hours[0]), ("timestamp", "<=", hours[-1])]
    frame = pd.concat([pd.read_parquet(path, filters=window) for path in paths], ignore_index=True)
    frame["stream_id"] = frame["stream_id"].astype(str)
    frame["timestamp"] = frame["timestamp"].dt.tz_convert(hours.tz)
    return frame


def _table(frame: pd.DataFrame, start: dt.datetime, hours: pd.DatetimeIndex) -> dict[str, JsonValue]:
    """One list per stream: hour ``i`` covers ``start + i`` to ``start + i + 1`` hours, local time."""
    table = frame.pivot_table(index="timestamp", columns="stream_id", values="value", aggfunc="mean")
    table = table.reindex(hours)
    streams: dict[str, JsonValue] = {
        str(stream): [_value(float(v)) for v in table[stream].tolist()] for stream in sorted(table.columns)
    }
    return {"start": start.isoformat(), "hours": len(hours), "step": "PT1H", "streams": streams}
