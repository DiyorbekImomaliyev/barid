"""Operating hours from the graph: what kind of day a date is, and when a unit should run.

A unit's ``OperatingSchedule`` (``(unit)-[:FOLLOWS_SCHEDULE]->(s)``) lists its daily windows
per day type in local minutes after midnight, with the precedence that resolves a date to one
day type. The edge is versioned: its ``from`` and ``until`` dates (inclusive, a missing bound
unbounded) say when the unit follows that schedule, so a work order that changes a unit's
hours partway through its history is judged date by date. The facts the precedence needs
come from the site's graph events: closures and public holidays, Ramadan and the academic
terms. A date is resolved by :func:`barid.features.calendar.classify_day`, the function the
campus twin runs its own schedules through, so a rule and the controller it audits cannot
disagree about what day it was.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from barid.fdd.context import minute_of_day, to_timestamp
from barid.features.calendar import classify_day

__all__ = [
    "DAY_TYPES",
    "OperatingSchedule",
    "ScheduleVersion",
    "SiteCalendar",
    "clock",
    "closed_days",
    "day_types",
    "hours_text",
    "local_date",
    "read_schedule",
    "read_versions",
    "scheduled_hours",
    "site_calendar",
    "version_in_force",
    "version_index",
    "versions_by_sample",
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


def _day(value: object) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(getattr(value, "text", value))[:10])


@dataclass(frozen=True, slots=True)
class ScheduleVersion:
    """One ``FOLLOWS_SCHEDULE`` edge: the schedule and the inclusive dates it is in force."""

    schedule: OperatingSchedule
    start: dt.date | None
    """The edge's ``from``; None means since ever."""
    until: dt.date | None
    """The edge's ``until``; None means for good."""

    def in_force(self, day: dt.date) -> bool:
        return (self.start is None or self.start <= day) and (self.until is None or day <= self.until)

    @property
    def label(self) -> str:
        """The schedule's id and version, as a fault note names them."""
        if self.start and self.until:
            return f"{self.schedule.id}, in force {self.start.isoformat()} to {self.until.isoformat()}"
        if self.start:
            return f"{self.schedule.id}, in force from {self.start.isoformat()}"
        if self.until:
            return f"{self.schedule.id}, in force until {self.until.isoformat()}"
        return f"{self.schedule.id}, in force on every date"


def read_versions(value: object) -> tuple[ScheduleVersion, ...]:
    """The ``[{from, until, schedule}]`` edges a binding query returned, latest version first.

    When two edges are in force on one date (``check_schedule_versions`` reports that), the one
    that started later wins, then the lower schedule id, so the choice never depends on order.
    """
    if not isinstance(value, Sequence) or isinstance(value, str):
        return ()
    versions: list[ScheduleVersion] = []
    for edge in value:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(edge, Mapping):
            continue
        props: Mapping[str, object] = edge  # pyright: ignore[reportUnknownVariableType]
        schedule = read_schedule(props.get("schedule"))
        if schedule is not None:
            versions.append(ScheduleVersion(schedule, _day(props.get("from")), _day(props.get("until"))))
    versions.sort(key=lambda v: v.schedule.id)
    versions.sort(key=lambda v: v.start or dt.date.min, reverse=True)
    return tuple(versions)


def version_index(versions: Sequence[ScheduleVersion], day: dt.date) -> int:
    """The index in ``versions`` of the version that judges ``day``, or -1 when none is in force."""
    return next((i for i, v in enumerate(versions) if v.in_force(day)), -1)


def version_in_force(versions: Sequence[ScheduleVersion], day: dt.date) -> ScheduleVersion | None:
    """The version that judges ``day``, or None when no schedule is in force then."""
    index = version_index(versions, day)
    return versions[index] if index >= 0 else None


def versions_by_sample(local: pd.DatetimeIndex, versions: Sequence[ScheduleVersion]) -> np.ndarray:
    """Per sample, the index in ``versions`` of the version in force on its local date, or -1."""
    if not versions:
        return np.full(len(local), -1, dtype=int)
    codes, dates = pd.factorize(local.normalize())
    resolved = np.array([version_index(versions, local_date(d)) for d in pd.DatetimeIndex(dates)], dtype=int)
    return resolved[codes] if len(resolved) else np.zeros(0, dtype=int)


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
