"""Time masks built from graph context: timetables, weekends and calendar events.

The context rules ask questions that telemetry alone cannot answer ("is anyone scheduled in
the rooms this zone serves right now?", "is this Ramadan, and are we outside its working
hours?"). The graph answers them as small lists of slots and windows; these helpers turn
those lists into boolean masks aligned with a series index, in the site's local time.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

__all__ = ["local_index", "minute_of_day", "scheduled_mask", "to_timestamp", "window_mask"]

_ZONE_SUFFIX = re.compile(r"\[(?P<zone>[^\]]+)\]$")


def local_index(index: pd.DatetimeIndex, tz: str) -> pd.DatetimeIndex:
    """``index`` in the site's time zone (a naive index is taken to be local already)."""
    if index.tz is None:
        return index.tz_localize(tz)
    return index.tz_convert(tz)


def minute_of_day(index: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray(index.hour * 60 + index.minute)


def to_timestamp(value: object, tz: str) -> pd.Timestamp:
    """Convert a value read from Relate (datetime, date, Temporal or ISO text) to a timestamp.

    Zone-named datetimes come back from Relate as ``Temporal`` objects whose text ends in
    ``[Area/City]``; the bracket is stripped and the zone applied. Dates are midnight local.
    """
    if isinstance(value, pd.Timestamp):
        stamp = value
    elif isinstance(value, dt.datetime):
        stamp = pd.Timestamp(value)
    elif isinstance(value, dt.date):
        stamp = pd.Timestamp(value.year, value.month, value.day)
    else:
        text = str(getattr(value, "text", value))
        zone = _ZONE_SUFFIX.search(text)
        stamp = pd.Timestamp(_ZONE_SUFFIX.sub("", text))
        if zone:
            stamp = stamp.tz_convert(zone["zone"]) if stamp.tzinfo else stamp.tz_localize(zone["zone"])
    if not isinstance(stamp, pd.Timestamp):
        msg = f"not a point in time: {value!r}"
        raise ValueError(msg)
    return stamp.tz_localize(tz) if stamp.tzinfo is None else stamp.tz_convert(tz)


Window = tuple[pd.Timestamp, pd.Timestamp]


def scheduled_mask(
    index: pd.DatetimeIndex,
    slots: Iterable[Mapping[str, object]],
    *,
    precool_min: int = 0,
    ramadan: Sequence[Window] = (),
    terms: Sequence[tuple[pd.Timestamp, pd.Timestamp, str]] = (),
) -> np.ndarray:
    """True inside any weekly slot ``{dow, start_min, end_min}`` (ISO weekday, local minutes).

    Cooling may legitimately start ``precool_min`` before a slot, so that lead time counts as
    scheduled too. A timetable is only valid when it runs: a slot tagged ``regime`` ``ramadan``
    or ``regular`` applies only inside or outside Ramadan, and when academic ``terms`` are
    given, a slot applies only inside a term of its kind (``summer`` slots in summer terms,
    the others in regular ones). Untagged slots apply every week.
    """
    dow = np.asarray(index.isocalendar().day, dtype=int) if len(index) else np.zeros(0, dtype=int)
    minute = minute_of_day(index)
    in_ramadan = window_mask(index, ramadan)
    term_kind = np.full(len(index), "", dtype=object)
    for start, end, kind in terms:
        term_kind[(index >= start) & (index < end)] = kind
    mask = np.zeros(len(index), dtype=bool)
    for slot in slots:
        start = int(str(slot["start_min"])) - precool_min
        end = int(str(slot["end_min"]))
        hit = (dow == int(str(slot["dow"]))) & (minute >= start) & (minute < end)
        regime = slot.get("regime")
        if regime is not None:
            hit &= in_ramadan if regime == "ramadan" else ~in_ramadan
        if terms and slot.get("summer") is not None:
            hit &= term_kind == ("summer" if slot["summer"] else "regular")
        mask |= hit
    return mask


def window_mask(index: pd.DatetimeIndex, windows: Sequence[Window]) -> np.ndarray:
    """True for samples inside any half-open ``[start, end)`` window."""
    mask = np.zeros(len(index), dtype=bool)
    for start, end in windows:
        mask |= (index >= start) & (index < end)
    return mask
