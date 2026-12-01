"""One labelling of days into the slices every evaluation reports.

FDD, M&V, unexplained-energy detection, federated forecasting and the agent evaluation all cut
their metrics the same way, so a number under "summer" means the same days everywhere. The
slices overlap (a Ramadan day can also be a weekend day), so a day carries every label that
applies and each metric is reported once per slice.

The calendar facts that need a calendar library (Ramadan, public holidays) are inputs, not
imports: this module sits in the shared-library layer beside ``barid.features`` and may not
import it. The caller reads them from ``barid.features.calendar`` or from the graph's events.
Days are local dates of the site (Asia/Qatar for the campus).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import pandas as pd

__all__ = ["SLICES", "Slice", "SliceCount", "label_days", "rate_by_slice"]

QATAR_WEEKEND = frozenset({4, 5})
"""Python weekday numbers of Friday and Saturday."""


class Slice(StrEnum):
    SUMMER = "summer"
    SHOULDER = "shoulder"
    WINTER = "winter"
    RAMADAN = "ramadan"
    HOLIDAY = "eid_and_holidays"
    WEEKEND = "weekend"


SLICES: tuple[Slice, ...] = tuple(Slice)

_SEASONS: dict[Slice, frozenset[int]] = {
    Slice.SUMMER: frozenset({6, 7, 8, 9}),
    Slice.SHOULDER: frozenset({4, 5, 10, 11}),
    Slice.WINTER: frozenset({12, 1, 2, 3}),
}
"""Calendar months of the three seasons: coils never shut in summer, mild days raise false alarms in
the shoulder months, zones sit below setpoint in winter."""


def label_days(
    days: Iterable[dt.date],
    *,
    ramadan: Collection[dt.date] = (),
    holidays: Collection[dt.date] = (),
    weekend: Collection[int] = QATAR_WEEKEND,
) -> pd.DataFrame:
    """One boolean column per slice for each day (the index is the day, in the order given)."""
    index = pd.Index(list(days), name="day")
    month = np.array([d.month for d in index], dtype=int)
    weekday = np.array([d.weekday() for d in index], dtype=int)
    ramadan_days, holiday_days = set(ramadan), set(holidays)
    columns: dict[str, np.ndarray[tuple[int], np.dtype[np.bool_]]] = {
        str(s): np.isin(month, sorted(months)) for s, months in _SEASONS.items()
    }
    columns[str(Slice.RAMADAN)] = np.array([d in ramadan_days for d in index], dtype=bool)
    columns[str(Slice.HOLIDAY)] = np.array([d in holiday_days for d in index], dtype=bool)
    columns[str(Slice.WEEKEND)] = np.isin(weekday, sorted(weekend))
    return pd.DataFrame(columns, index=index, columns=[str(s) for s in SLICES])


@dataclass(frozen=True, slots=True)
class SliceCount:
    """Days in a slice, and how many of them had the event (an alarm, a hit, a miss)."""

    days: int
    events: int

    @property
    def rate(self) -> float | None:
        """Events per day in the slice; None when the slice holds no day (never a made-up zero)."""
        return None if self.days == 0 else self.events / self.days


def rate_by_slice(labels: pd.DataFrame, event: pd.Series) -> dict[str, SliceCount]:
    """Per slice (and ``all``): days in the slice and days of them where ``event`` holds.

    ``event`` is indexed like ``labels``; days it does not cover are left out of every count.
    """
    common = labels.index.intersection(event.index)
    hit = event.loc[common].to_numpy(dtype=bool)
    out = {"all": SliceCount(int(common.size), int(hit.sum()))}
    for name in labels.columns:
        inside = labels.loc[common, name].to_numpy(dtype=bool)
        out[str(name)] = SliceCount(int(inside.sum()), int((inside & hit).sum()))
    return out
