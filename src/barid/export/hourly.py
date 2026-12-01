"""The recent hourly readings the explorer shows at the app time.

ADR-002 keeps raw series out of the graph: the twin writes its hourly streams as long-form
Parquet beside the store (``stores/timeseries/<store id>/``). The explorer's 3D values, its
inspector and its connections read one hour of a few streams, so the bundle carries only
those streams for the last ``days`` days of the store, as one wide table: a start instant, an
hourly step and one list per stream (``null`` for an hour without a reading).
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import relate

from barid.export.wire import ExportError, JsonValue
from barid.schema import Label, Rel

__all__ = ["HOURLY_DAYS", "POINT_SUFFIXES", "hourly_readings"]

HOURLY_DAYS = 31
"""Days of hourly readings in the bundle, to the store's last day of data: a month view of them is whole."""

POINT_SUFFIXES = (".ZN_T", ".ZN_SP", ".FAN_STATUS", ".SAT", ".SAT_SP", ".CHWS_T", ".CHWR_T")
"""Room-group air temperature and setpoint; each air unit's fan status, supply air temperature and its
target; each cooling station's chilled-water supply and return: the readings behind a finding's lanes."""

_FILES = ("points.parquet", "meters.parquet")

_SITE_TZ = f"MATCH (s:`{Label.SITE}`) RETURN s.tz AS tz ORDER BY tz LIMIT 1"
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
    tz_row = db.execute(_SITE_TZ).fetchall()
    tz = ZoneInfo(str(tz_row[0]["tz"]) if tz_row and tz_row[0]["tz"] else "UTC")
    meters = {str(row["id"]) for row in db.execute(_CHW_METERS).fetchall()}
    start = dt.datetime.combine(end - dt.timedelta(days=days - 1), dt.time(), tzinfo=tz)
    hours = pd.date_range(start, periods=days * 24, freq="h")
    window = [("timestamp", ">=", hours[0]), ("timestamp", "<=", hours[-1])]

    frames = [pd.read_parquet(folder / name, filters=window) for name in _FILES]
    frame = pd.concat(frames, ignore_index=True)
    frame["stream_id"] = frame["stream_id"].astype(str)
    frame["timestamp"] = frame["timestamp"].dt.tz_convert(tz)
    wanted = frame["stream_id"].isin(sorted(meters)) | frame["stream_id"].str.endswith(POINT_SUFFIXES)
    table = (
        frame[wanted]
        .pivot_table(index="timestamp", columns="stream_id", values="value", aggfunc="mean")
        .reindex(hours)
    )
    streams: dict[str, JsonValue] = {
        str(stream): [_value(float(v)) for v in table[stream].tolist()] for stream in sorted(table.columns)
    }
    return {"start": start.isoformat(), "hours": len(hours), "step": "PT1H", "streams": streams}
