"""Small pre-aggregated series for the explorer's charts.

The browser never receives raw readings. It gets these compact series:

* **Daily meter totals**, summed from DayProfile aggregates in the store (not just the
  exported subset), capped to the most recent ``days`` per meter, and the site calendar's
  kind of each of those days.
* **Annual building energy**: for each meter kind, every building's metered energy over
  one stated window (the last 365 days of that kind's data), with the floor-area intensity
  when the building's meters cover every day of it. The browser holds only the recent
  DayProfiles, so it could not compute a year itself.
* **The M&V series** behind a verified outcome: daily baseline prediction, metered actual
  and the baseline's prediction interval. The M&V stage writes it beside the store
  (ADR-002 keeps series out of the graph), so it arrives here as a file with the columns
  in :data:`MV_COLUMNS`.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import relate

from barid.export.wire import ExportError, JsonValue
from barid.schema import Label, Rel

__all__ = [
    "ANNUAL_DAYS",
    "MV_COLUMNS",
    "MvPoint",
    "annual_building_energy",
    "campus_calendar",
    "daily_meter_totals",
    "mv_points",
    "read_mv_series",
]

MV_COLUMNS = ("day", "baseline_kwh", "actual_kwh")
"""Required columns of an M&V series file; ``lower_kwh`` and ``upper_kwh`` are optional."""

ANNUAL_DAYS = 365
"""Length of the window the annual building energy is summed over."""

_ROW_CAP = 2_000_000

_METERS = (
    f"MATCH (m:`{Label.METER}`) WHERE EXISTS {{ (m)-[:`{Rel.HAS_DAY}`]->() }} "
    f"OPTIONAL MATCH (m)-[:`{Rel.METERS}`]->(t) "
    "RETURN m.id AS id, m.kind AS kind, m.unit AS unit, collect(t.id) AS targets "
    "ORDER BY id LIMIT $limit"
)
_DAILY = (
    f"MATCH (m:`{Label.METER}`)-[:`{Rel.HAS_DAY}`]->(d:`{Label.DAY_PROFILE}`) "
    "RETURN m.id AS meter, d.day AS day, sum(d.kwh) AS kwh "
    "ORDER BY meter, day LIMIT $limit"
)
_CALENDAR = (
    f"MATCH (d:`{Label.DAY_PROFILE}`) WHERE d.day_type IS NOT NULL "
    "RETURN d.day AS day, min(d.day_type) AS day_type ORDER BY day LIMIT $limit"
)
# Meters on the Building itself: a plant or transfer-station meter is not one building's use.
_BUILDING_DAYS = (
    f"MATCH (b:`{Label.BUILDING}`)<-[:`{Rel.METERS}`]-(m:`{Label.METER}`)"
    f"-[:`{Rel.HAS_DAY}`]->(d:`{Label.DAY_PROFILE}`) "
    "WHERE m.kind IS NOT NULL AND d.kwh IS NOT NULL "
    "RETURN b.id AS building, b.floor_area_m2 AS area, m.kind AS kind, m.unit AS unit, m.id AS meter, "
    "d.day AS day, sum(d.kwh) AS kwh ORDER BY building, meter, day LIMIT $limit"
)


@dataclass(frozen=True, slots=True)
class MvPoint:
    """One day of an M&V comparison, in kWh."""

    day: dt.date
    baseline: float
    actual: float
    lower: float | None = None
    upper: float | None = None

    def to_json(self) -> dict[str, JsonValue]:
        return {
            "day": self.day.isoformat(),
            "baseline": round(self.baseline, 2),
            "actual": round(self.actual, 2),
            "lower": None if self.lower is None else round(self.lower, 2),
            "upper": None if self.upper is None else round(self.upper, 2),
        }


def campus_calendar(db: relate.Connection, days: int) -> list[list[JsonValue]]:
    """The site calendar's kind of each day (term, break, ramadan, saturday, closed): the last ``days``.

    Every DayProfile of a day carries that day's type from the one site calendar, so one type per day
    is the calendar; the browser reads it for the day the app time stands on.
    """
    rows = db.execute(_CALENDAR, {"limit": _ROW_CAP}).fetchall()
    return [[row["day"].isoformat(), str(row["day_type"])] for row in rows][-days:]


def daily_meter_totals(db: relate.Connection, days: int) -> list[dict[str, JsonValue]]:
    """Per-meter daily kWh from DayProfiles, newest ``days`` per meter, oldest first."""
    by_meter: dict[str, list[list[JsonValue]]] = {}
    for row in db.execute(_DAILY, {"limit": _ROW_CAP}).fetchall():
        kwh = row["kwh"]
        if kwh is None or not math.isfinite(kwh):
            continue
        by_meter.setdefault(str(row["meter"]), []).append([row["day"].isoformat(), round(float(kwh), 2)])
    meters: list[dict[str, JsonValue]] = []
    for row in db.execute(_METERS, {"limit": _ROW_CAP}).fetchall():
        points = by_meter.get(str(row["id"]), [])[-days:]
        meters.append(
            {
                "id": row["id"],
                "kind": row["kind"],
                "unit": row["unit"],
                "targets": sorted(str(t) for t in row["targets"]),
                "days": list(points),
            }
        )
    return meters


@dataclass(slots=True)
class _BuildingKind:
    area: float | None
    units: set[str | None] = field(default_factory=set)
    days: dict[str, dict[dt.date, float]] = field(default_factory=dict)
    """Finite daily kWh per meter."""


def annual_building_energy(db: relate.Connection, days: int = ANNUAL_DAYS) -> list[dict[str, JsonValue]]:
    """Each building's metered energy per meter kind over the last ``days`` days of that kind.

    The window ends on the latest day any building meter of the kind recorded. A building's
    ``days`` is the number of window days that every one of its meters covers; its
    ``kwh_per_m2`` (energy over floor area for the window) is given only when that is the
    whole window, so a part year is never passed off as a year.
    """
    groups: dict[str, dict[str, _BuildingKind]] = {}
    for row in db.execute(_BUILDING_DAYS, {"limit": _ROW_CAP}).fetchall():
        kwh = row["kwh"]
        if kwh is None or not math.isfinite(kwh):
            continue
        area = row["area"]
        entry = groups.setdefault(str(row["kind"]), {}).setdefault(
            str(row["building"]), _BuildingKind(area=None if area is None else float(area))
        )
        entry.units.add(row["unit"])
        entry.days.setdefault(str(row["meter"]), {})[row["day"]] = float(kwh)

    annual: list[dict[str, JsonValue]] = []
    for kind, buildings in sorted(groups.items()):
        units = set().union(*(b.units for b in buildings.values()))
        if len(units) != 1:
            shown = ", ".join(sorted(str(u) for u in units))
            msg = f"{kind} meters on buildings use more than one unit ({shown}); annual totals would mix them"
            raise ExportError(msg)
        end = max(day for b in buildings.values() for series in b.days.values() for day in series)
        start = end - dt.timedelta(days=days - 1)
        rows: list[dict[str, JsonValue]] = []
        for building, entry in sorted(buildings.items()):
            window = [[v for d, v in series.items() if start <= d <= end] for series in entry.days.values()]
            covered = min(len(series) for series in window)
            kwh = sum(sum(series) for series in window)
            area = entry.area if entry.area and entry.area > 0 else None
            rows.append(
                {
                    "id": building,
                    "meters": sorted(entry.days),
                    "kwh": round(kwh, 1),
                    "days": covered,
                    "floor_area_m2": entry.area,
                    "kwh_per_m2": round(kwh / area, 2) if area and covered == days else None,
                }
            )
        annual.append(
            {
                "kind": kind,
                "unit": units.pop(),
                "start": start.isoformat(),
                "end": end.isoformat(),
                "days": days,
                "buildings": rows,
            }
        )
    return annual


def _optional(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def read_mv_series(path: Path) -> list[MvPoint]:
    """Read an M&V series from Parquet, CSV or JSON records; rows are sorted by day."""
    readers = {".parquet": pd.read_parquet, ".csv": pd.read_csv, ".json": pd.read_json}
    reader = readers.get(path.suffix.lower())
    if reader is None:
        msg = f"{path}: M&V series must be .parquet, .csv or .json"
        raise ExportError(msg)
    frame = reader(path)
    missing = [column for column in MV_COLUMNS if column not in frame.columns]
    if missing:
        msg = f"{path}: missing column(s) {', '.join(missing)}"
        raise ExportError(msg)
    frame["day"] = pd.to_datetime(frame["day"]).dt.date
    frame = frame.sort_values("day")
    return list(mv_points(frame.to_dict("records")))


def mv_points(records: Iterable[dict[str, Any]]) -> Iterable[MvPoint]:
    """Turn M&V records (with :data:`MV_COLUMNS`) into points, skipping days with no reading."""
    for record in records:
        baseline, actual = _optional(record["baseline_kwh"]), _optional(record["actual_kwh"])
        if baseline is None or actual is None:
            continue
        yield MvPoint(
            day=record["day"],
            baseline=baseline,
            actual=actual,
            lower=_optional(record.get("lower_kwh")),
            upper=_optional(record.get("upper_kwh")),
        )
