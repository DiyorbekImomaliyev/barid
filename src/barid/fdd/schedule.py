"""Operating hours from the graph: what kind of day a date is, and when a unit should run.

A unit's ``OperatingSchedule`` (``(unit)-[:FOLLOWS_SCHEDULE]->(s)``) lists its daily windows
per day type in local minutes after midnight, with the precedence that resolves a date to one
day type. The facts that precedence needs come from the site's graph events: closures and
public holidays, Ramadan and the academic terms. A date is resolved by
:func:`barid.twin.timetable.classify_day`, the function the campus twin runs its own schedules
through, so a rule and the controller it audits cannot disagree about what day it was.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from barid.fdd.context import minute_of_day, to_timestamp
from barid.twin.timetable import classify_day

__all__ = [
    "DAY_TYPES",
    "OperatingSchedule",
    "SiteCalendar",
    "clock",
    "closed_days",
    "day_types",
    "hours_text",
    "local_date",
    "read_schedule",
    "scheduled_hours",
    "site_calendar",
]

DAY_TYPES = ("closed", "saturday", "ramadan", "term", "break")
"""The day types :func:`classify_day` resolves, in the precedence it applies."""

Window = tuple[int, int]
DaySpan = tuple[dt.date, dt.date]


@dataclass(frozen=True, slots=True)
class OperatingSchedule:
    """One schedule node: its identity and its windows per day type."""

    id: str
    name: str
    windows: Mapping[str, tuple[Window, ...]]

    def hours(self, day_type: str) -> tuple[Window, ...]:
        return self.windows.get(day_type, ())


def _ints(value: object) -> list[int]:
    if not isinstance(value, Sequence) or isinstance(value, str):
        return []
    return [int(str(v)) for v in value]  # pyright: ignore[reportUnknownVariableType]


def read_schedule(value: object) -> OperatingSchedule | None:
    """The schedule a binding query returned, or None when the unit follows none.

    A schedule that declares a different precedence is refused rather than guessed at: its
    day types would mean something :func:`classify_day` does not implement.
    """
    if not isinstance(value, Mapping):
        return None
    props: Mapping[str, object] = value  # pyright: ignore[reportUnknownVariableType]
    precedence = [str(p) for p in props.get("precedence") or ()]  # pyright: ignore[reportUnknownVariableType, reportGeneralTypeIssues]
    if precedence != list(DAY_TYPES):
        msg = f"schedule {props.get('id')} declares precedence {precedence}, not {list(DAY_TYPES)}"
        raise ValueError(msg)
    windows = {
        day_type: tuple(
            zip(
                _ints(props.get(f"{day_type}_start_min")),
                _ints(props.get(f"{day_type}_end_min")),
                strict=True,
            )
        )
        for day_type in DAY_TYPES
    }
    return OperatingSchedule(str(props.get("id")), str(props.get("name") or props.get("id")), windows)


def local_date(stamp: pd.Timestamp) -> dt.date:
    return dt.date(stamp.year, stamp.month, stamp.day)


def _span(event: Mapping[str, object], tz: str) -> DaySpan:
    """The local dates an event covers (its end is exclusive, at local midnight)."""
    end = to_timestamp(event["end"], tz)
    last = local_date(end) - dt.timedelta(days=1 if end == end.normalize() else 0)
    return local_date(to_timestamp(event["start"], tz)), last


def _within(day: dt.date, spans: Sequence[DaySpan]) -> bool:
    return any(first <= day <= last for first, last in spans)


@dataclass(frozen=True, slots=True)
class SiteCalendar:
    """The calendar facts a day type is resolved from, as read from the site's events."""

    closures: Mapping[dt.date, str]
    """Closed dates, with the event that closes them."""
    terms: tuple[DaySpan, ...]
    ramadan: tuple[DaySpan, ...]

    def day_type(self, day: dt.date) -> str:
        return classify_day(
            day.isoweekday(),
            closed=day in self.closures,
            in_term=_within(day, self.terms),
            in_ramadan=_within(day, self.ramadan),
        )


def site_calendar(
    *,
    closures: Sequence[Mapping[str, object]],
    terms: Sequence[Mapping[str, object]],
    ramadan: Sequence[Mapping[str, object]],
    tz: str,
) -> SiteCalendar:
    closed: dict[dt.date, str] = {}
    for event in closures:
        first, last = _span(event, tz)
        for offset in range((last - first).days + 1):
            closed.setdefault(first + dt.timedelta(days=offset), str(event.get("name") or "closure"))
    return SiteCalendar(
        closures=closed,
        terms=tuple(_span(t, tz) for t in terms),
        ramadan=tuple(_span(r, tz) for r in ramadan),
    )


def day_types(local: pd.DatetimeIndex, calendar: SiteCalendar) -> np.ndarray:
    """The day type of every sample's local date."""
    codes, dates = pd.factorize(local.normalize())
    resolved = np.array([calendar.day_type(local_date(d)) for d in pd.DatetimeIndex(dates)], dtype=object)
    return resolved[codes] if len(resolved) else np.zeros(0, dtype=object)


def scheduled_hours(
    local: pd.DatetimeIndex, types: np.ndarray, schedule: OperatingSchedule, *, lead_min: int
) -> np.ndarray:
    """True where a sample starts inside a window of its day's type.

    A window opens ``lead_min`` early, because cooling may legitimately start before people
    arrive (the same pre-cooling allowance the timetable exemption uses).
    """
    minute = minute_of_day(local)
    mask = np.zeros(len(local), dtype=bool)
    for day_type in DAY_TYPES:
        on_day = types == day_type
        for start, end in schedule.hours(day_type):
            mask |= on_day & (minute >= start - lead_min) & (minute < end)
    return mask


def closed_days(types: np.ndarray, schedule: OperatingSchedule) -> np.ndarray:
    """True on days whose type the schedule keeps no hours for."""
    return np.isin(types, [t for t in DAY_TYPES if not schedule.hours(t)])


def clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def hours_text(windows: Sequence[Window]) -> str:
    if not windows:
        return "no hours"
    return " and ".join(f"{clock(start)}-{clock(end)}" for start, end in windows)
