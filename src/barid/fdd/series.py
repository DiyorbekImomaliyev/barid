"""Where rule inputs come from: raw time series, kept outside the graph (ADR-002).

The graph knows *which* stream plays a role (``Point.stream_id``); a :class:`SeriesSource`
knows how to fetch it. Every source hands rules the same shape: a frame indexed by a
regular, time-zone-aware grid, one column per stream, SI units. A regular grid matters
because persistence is counted in samples, and a gap must break a run rather than join two.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol

import pandas as pd

from barid.fdd.modes import infer_step

__all__ = ["FrameSource", "MissingStreamError", "ParquetSource", "SeriesSource", "regularise", "to_si"]


class MissingStreamError(KeyError):
    """The graph names a stream the source does not have."""


class SeriesSource(Protocol):
    def load(self, stream_ids: Sequence[str]) -> pd.DataFrame:
        """Return the named streams as columns of one regular, time-zone-aware frame."""
        ...


def regularise(frame: pd.DataFrame, tz: str | dt.tzinfo | None = None) -> pd.DataFrame:
    """Sort, drop duplicate stamps, and reindex onto a regular grid.

    An aware index keeps its zone (so faults are stamped in the building's own time); a
    naive one is localised to ``tz``, which is then required.
    """
    frame = pd.DataFrame(frame.loc[~frame.index.duplicated(keep="first")]).sort_index()
    index = pd.DatetimeIndex(frame.index)
    if index.tz is None:
        if tz is None:
            msg = "naive timestamps need a time zone"
            raise ValueError(msg)
        index = index.tz_localize(tz)
    frame.index = index
    if len(index) < 2:
        return frame
    grid = pd.date_range(index[0], index[-1], freq=infer_step(index))
    return frame.reindex(grid)


class FrameSource:
    """Streams already in memory, as one frame whose columns are stream ids."""

    def __init__(self, frame: pd.DataFrame, *, tz: str | dt.tzinfo | None = None) -> None:
        self._frame = regularise(frame, tz)

    @property
    def frame(self) -> pd.DataFrame:
        return self._frame

    def load(self, stream_ids: Sequence[str]) -> pd.DataFrame:
        return _select(self._frame, stream_ids)


class ParquetSource:
    """A folder of Parquet files in long form: ``timestamp``, ``stream_id``, ``value``.

    Every file under the folder is read once and pivoted to one wide frame. Long form is
    what the Barid twin writes, because buildings differ in which streams they have.
    """

    def __init__(self, root: Path, *, tz: str = "Asia/Qatar") -> None:
        self._root = root
        self._tz = tz
        self._frame: pd.DataFrame | None = None

    def _wide(self) -> pd.DataFrame:
        if self._frame is None:
            files = sorted(self._root.rglob("*.parquet"))
            if not files:
                msg = f"no Parquet files under {self._root}"
                raise FileNotFoundError(msg)
            long = pd.concat([pd.read_parquet(f, columns=["timestamp", "stream_id", "value"]) for f in files])
            wide = long.pivot_table(index="timestamp", columns="stream_id", values="value", aggfunc="mean")
            self._frame = regularise(wide, self._tz)
        return self._frame

    def load(self, stream_ids: Sequence[str]) -> pd.DataFrame:
        return _select(self._wide(), stream_ids)


_PERCENT = {"%", "percent", "pct"}
_FAHRENHEIT = {"degF", "°F", "F"}


def to_si(frame: pd.DataFrame, units: Mapping[str, str]) -> pd.DataFrame:
    """Convert columns to the units rules assume, using the unit the graph records per stream.

    Rules work in degrees Celsius and in fractions 0-1 for actuators; a building may log
    percent and Fahrenheit. Columns with any other (or no) unit pass through unchanged.
    """
    converted = frame.copy()
    for column in converted.columns:
        unit = units.get(str(column))
        if unit in _PERCENT:
            converted[column] = converted[column] / 100.0
        elif unit in _FAHRENHEIT:
            converted[column] = (converted[column] - 32.0) / 1.8
    return converted


def _select(frame: pd.DataFrame, stream_ids: Sequence[str]) -> pd.DataFrame:
    missing = [s for s in stream_ids if s not in frame.columns]
    if missing:
        raise MissingStreamError(", ".join(missing))
    return frame.loc[:, list(dict.fromkeys(stream_ids))]
