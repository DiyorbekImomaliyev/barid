"""Small pre-aggregated series for the explorer's charts.

The browser never receives raw readings. It gets two compact series:

* **Daily meter totals**, summed from DayProfile aggregates in the store (not just the
  exported subset), capped to the most recent ``days`` per meter.
* **The M&V series** behind a verified outcome: daily baseline prediction, metered actual
  and the baseline's prediction interval. The M&V stage writes it beside the store
  (ADR-002 keeps series out of the graph), so it arrives here as a file with the columns
  in :data:`MV_COLUMNS`.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import relate

from barid.export.wire import ExportError, JsonValue
from barid.schema import Label, Rel

__all__ = ["MV_COLUMNS", "MvPoint", "daily_meter_totals", "mv_points", "read_mv_series"]

MV_COLUMNS = ("day", "baseline_kwh", "actual_kwh")
"""Required columns of an M&V series file; ``lower_kwh`` and ``upper_kwh`` are optional."""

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
