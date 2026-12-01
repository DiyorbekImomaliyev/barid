"""Expected use, read through the catalogue's one contract for campus and hotel.

A rule that judges a room by what it was expected to be used for (vacant, rented, booked) reads
``agent_expected_use``, the same query the agent and the app read, so the rule and the person
looking at its finding see the same intervals. The query states intervals only where something
is known: time with no row is never judged as if it were one state or another.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
import numpy.typing as npt
import pandas as pd
import relate

from barid.catalog import Query

__all__ = [
    "EXPECTED_USE",
    "ExpectedUse",
    "Use",
    "inside",
    "local_stamp",
    "minutes_to_next",
    "row_number",
    "uses",
]

EXPECTED_USE = "agent_expected_use"
_ROW_CAP = 1_000_000
"""A building's rows over a GRMS trend window are tens of thousands; the cap only bounds the read."""


@dataclass(frozen=True, slots=True)
class Use:
    """One interval of expected use of one room, in the site's own time zone."""

    space: str
    start: pd.Timestamp
    end: pd.Timestamp
    state: str
    people: int | None
    ref: str | None


class ExpectedUse:
    """Expected-use intervals per room, read once per scope (a building) and window."""

    def __init__(self, db: relate.Connection, query: Query) -> None:
        self._db = db
        self._query = query
        self._cache: dict[tuple[str, dt.date, dt.date, str], dict[str, list[Use]]] = {}

    def for_spaces(
        self, spaces: Collection[str], *, scope: str, since: dt.date, until: dt.date, tz: str
    ) -> list[Use]:
        """The intervals of ``spaces`` (rooms inside ``scope``) from ``since`` to ``until``, local dates."""
        key = (scope, since, until, tz)
        if key not in self._cache:
            params = {
                "space": scope,
                "since": since.isoformat(),
                "until": until.isoformat(),
                "limit": _ROW_CAP,
            }
            by_space: dict[str, list[Use]] = {}
            for row in self._db.execute(self._query.statement, params).fetchall():
                use = _use(row, tz)
                by_space.setdefault(use.space, []).append(use)
            self._cache[key] = by_space
        rows = self._cache[key]
        return sorted((u for s in spaces for u in rows.get(s, [])), key=lambda u: (u.start, u.space))


def local_stamp(text: object, tz: str) -> pd.Timestamp:
    """A local date-time with no offset (as the catalogue returns it) placed in the site's zone."""
    return cast(pd.Timestamp, pd.Timestamp(str(text)).tz_localize(tz))


def _use(row: Mapping[str, object], tz: str) -> Use:
    people = row["expected_people"]
    ref = row["ref"]
    return Use(
        space=str(row["space"]),
        start=local_stamp(row["starts_at"], tz),
        end=local_stamp(row["ends_at"], tz),
        state=str(row["state"]),
        people=int(str(people)) if people is not None else None,
        ref=str(ref) if ref is not None else None,
    )


def uses(params: Mapping[str, object]) -> list[Use]:
    """The intervals the engine attached to a binding's params."""
    value = params.get(EXPECTED_USE)
    if not isinstance(value, Sequence) or isinstance(value, str):
        return []
    return [u for u in value if isinstance(u, Use)]  # pyright: ignore[reportUnknownVariableType]


def _bounds(
    index: pd.DatetimeIndex, rows: Sequence[Use]
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64]]:
    stamps = index.as_unit("ns").asi8
    starts = np.array([u.start.value for u in rows], dtype=np.int64)
    ends = np.array([u.end.value for u in rows], dtype=np.int64)
    return np.searchsorted(stamps, starts, side="left"), np.searchsorted(stamps, ends, side="left")


def row_number(index: pd.DatetimeIndex, rows: Sequence[Use], states: Collection[str]) -> pd.Series:
    """For each sample, the position of the interval in ``states`` holding it (start inclusive), else -1."""
    chosen = [u for u in rows if u.state in states]
    out = np.full(len(index), -1, dtype=np.int64)
    lo, hi = _bounds(index, chosen)
    for i, (a, z) in enumerate(zip(lo.tolist(), hi.tolist(), strict=True)):
        out[a:z] = i
    return pd.Series(out, index=index)


def inside(index: pd.DatetimeIndex, rows: Sequence[Use], states: Collection[str]) -> pd.Series:
    """Samples inside an interval whose state is one of ``states``."""
    return row_number(index, rows, states) >= 0


def minutes_to_next(index: pd.DatetimeIndex, rows: Sequence[Use], states: Collection[str]) -> pd.Series:
    """Minutes from each sample to the next interval in ``states`` that starts after it (inf when none)."""
    starts = np.array(sorted(u.start.value for u in rows if u.state in states), dtype=np.int64)
    stamps = index.as_unit("ns").asi8
    out = np.full(len(index), np.inf)
    if len(starts):
        nxt = np.searchsorted(starts, stamps, side="right")
        found = nxt < len(starts)
        out[found] = (starts[nxt[found]] - stamps[found]) / 60e9
    return pd.Series(out, index=index)
