"""``savings.json``: the daily series behind each measured fix's chart on the Savings screen.

The Outcome and the plan reach the browser through the graph. What the graph does not carry (ADR-002
keeps series out of it) is each fix's day-by-day adjusted baseline and metered cooling over its reporting
period. The bundle copies it from the committed report of the measurement (``reports/mv/<twin>_<id>.json``
and ``<twin>_<id>_daily.csv``) in kWh of electricity, converted at the Outcome's own ratio, with the days
that were measured and the site calendar's break and Ramadan stretches for shading, and the path of the
measurement report a person reads (``reports/mv/<twin>_<id>.md``). A fix whose report is not on the store's
meter is left out, and a store with none has no ``savings.json``.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any

import relate

from barid.export.series import campus_calendar
from barid.export.wire import JsonValue
from barid.paths import repo_root
from barid.schema import Label, Rel

__all__ = ["FILENAME", "FORMAT", "REPORT_DIR", "SHADED", "savings_series"]

FORMAT = "barid-savings/1"
"""Bumped when the Savings screen must read ``savings.json`` differently."""
FILENAME = "savings.json"
REPORT_DIR = repo_root() / "reports" / "mv"

_MEASURED = (
    f"MATCH (i:`{Label.INTERVENTION}`)-[:`{Rel.VERIFIED_BY}`]->(o:`{Label.OUTCOME}`) "
    f"OPTIONAL MATCH (o)-[:`{Rel.MEASURED_ON}`]->(m:`{Label.METER}`) "
    "RETURN i.id AS id, m.id AS meter ORDER BY o.reporting_end DESC, id LIMIT 100"
)
_CALENDAR_DAYS = 3660
SHADED = ("break", "ramadan")
"""The day types the chart shades: the stretches that explain a change in use."""


def _runs(calendar: list[list[JsonValue]], start: str, end: str) -> list[list[str]]:
    """Shaded stretches of one kind inside [start, end]: ``[first, last, kind]``."""
    runs: list[list[str]] = []
    for day, kind in ((str(d), str(k)) for d, k in calendar):
        if kind not in SHADED or not start <= day <= end:
            continue
        last = runs[-1] if runs else None
        if (
            last
            and last[2] == kind
            and (dt.date.fromisoformat(day) - dt.date.fromisoformat(last[1])).days == 1
        ):
            last[1] = day
        else:
            runs.append([day, day, kind])
    return runs


def _report(
    report_dir: Path, intervention: str, meter: str | None
) -> tuple[Path, dict[str, Any], list[dict[str, str]]] | None:
    """The committed report of this fix on this meter with its daily rows, or ``None``."""
    for path in sorted(report_dir.glob(f"*_{intervention}.json")):
        report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if report["meter"] != meter:
            continue
        daily = path.with_name(f"{path.stem}_daily.csv")
        with daily.open(encoding="utf-8", newline="") as handle:
            return daily, report, list(csv.DictReader(handle))
    return None


def savings_series(db: relate.Connection, report_dir: Path = REPORT_DIR) -> dict[str, Any] | None:
    """Each measured fix's daily series from its report, or ``None`` when the store has no measured fix."""
    measured = [(str(r["id"]), r["meter"]) for r in db.execute(_MEASURED).fetchall()]
    if not measured:
        return None
    calendar = campus_calendar(db, _CALENDAR_DAYS)
    fixes: dict[str, Any] = {}
    for intervention, meter in measured:
        found = _report(report_dir, intervention, meter)
        if found is None:
            continue
        daily, report, rows = found
        outcome = report["outcome"]
        ratio = outcome["saved_kwh_elec"] / outcome["saved_kwh"]
        start, end = report["plan"]["reporting"]
        report_md = daily.with_name(daily.name.removesuffix("_daily.csv") + ".md")
        fixes[intervention] = {
            "meter": meter,
            "unit": "kWh",
            "source": f"reports/mv/{daily.name}",
            "report": f"reports/mv/{report_md.name}" if report_md.is_file() else None,
            "reporting": [start, end],
            "window": report["plan"]["window_key"],
            "days": [
                [
                    row["day"],
                    round(float(row["baseline_kwh"]) * ratio, 1),
                    round(float(row["actual_kwh"]) * ratio, 1),
                ]
                for row in rows
            ],
            "calendar": _runs(calendar, start, end),
        }
    return {"format": FORMAT, "fixes": fixes} if fixes else None
