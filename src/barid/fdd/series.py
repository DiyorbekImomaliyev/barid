"""Where rule inputs come from: raw time series, kept outside the graph (ADR-002).

The graph knows *which* stream plays a role (``Point.stream_id``); a :class:`SeriesSource`
knows how to fetch it. Every source hands rules the same shape: a frame indexed by a
regular, time-zone-aware grid, one column per stream, SI units. A regular grid matters
because persistence is counted in samples, and a gap must break a run rather than join two.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

import numpy as np
import pandas as pd

from barid.fdd.modes import infer_step

__all__ = [
    "CHANGE_OF_VALUE",
    "FrameSource",
    "MissingStreamError",
    "ParquetSource",
    "SeriesSource",
    "StreamSource",
    "regularise",
    "source_for",
    "to_si",
]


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


CHANGE_OF_VALUE = "COV"
"""``streams.csv`` interval of a stream logged only when its value changes."""


@dataclass(frozen=True, slots=True)
class _Stream:
    values: pd.Series
    step: pd.Timedelta
    held_until: pd.Timestamp | None
    """For a change-of-value stream, the end of its log: the last value holds until then."""


class StreamSource:
    """A folder of long-form Parquet read stream by stream, each on its own clock.

    :class:`ParquetSource` pivots every file onto one grid. A hotel's guest rooms report on a
    10-minute change-of-value clock for three months beside hourly plant data for three years;
    one grid would be a 10-minute grid over three years for every stream. This source keeps
    each stream apart and builds a frame only for the streams one binding asks for, on the
    finest clock among them. The folder's ``streams.csv`` (``stream_id``, ``interval``) says
    which streams are change of value: such a stream holds its value until the next change,
    up to the end of its file. A sampled stream holds a value for one of its own intervals at
    most, so a missing sample still breaks persistence.
    """

    def __init__(self, root: Path, *, tz: str = "Asia/Qatar") -> None:
        self._root = root
        self._tz = tz
        self._streams: dict[str, _Stream] | None = None

    def _read(self) -> dict[str, _Stream]:
        if self._streams is None:
            files = sorted(self._root.rglob("*.parquet"))
            if not files:
                msg = f"no Parquet files under {self._root}"
                raise FileNotFoundError(msg)
            catalogue = self._root / "streams.csv"
            cov: set[str] = set()
            if catalogue.exists():
                listed = pd.read_csv(catalogue)
                if "interval" in listed.columns:
                    cov = set(listed.loc[listed["interval"] == CHANGE_OF_VALUE, "stream_id"].astype(str))
            streams: dict[str, _Stream] = {}
            for file in files:
                long = pd.read_parquet(file, columns=["timestamp", "stream_id", "value"])
                stamps = pd.DatetimeIndex(pd.to_datetime(long["timestamp"]))
                index = stamps.tz_localize(self._tz) if stamps.tz is None else stamps
                long.index = index
                end = cast(pd.Timestamp, index.max())
                held_rows = long["stream_id"].astype(str).isin(sorted(cov)).to_numpy()
                clock = _cov_clock(index[held_rows])
                for stream_id, group in long.groupby("stream_id", sort=False):
                    values = pd.Series(group["value"].to_numpy(dtype=float), index=group.index)
                    values = values.loc[~values.index.duplicated(keep="first")].sort_index()
                    name = str(stream_id)
                    if name in cov:
                        streams[name] = _Stream(values, clock, end)
                    else:
                        streams[name] = _Stream(values, _sampled_step(pd.DatetimeIndex(values.index)), None)
            self._streams = streams
        return self._streams

    def load(self, stream_ids: Sequence[str]) -> pd.DataFrame:
        streams = self._read()
        ids = list(dict.fromkeys(stream_ids))
        missing = [s for s in ids if s not in streams]
        if missing:
            raise MissingStreamError(", ".join(missing))
        chosen = [streams[s] for s in ids]
        step = min(s.step for s in chosen)
        start = min(s.values.index[0] for s in chosen if len(s.values))
        end = max(s.held_until or s.values.index[-1] for s in chosen if len(s.values))
        grid = pd.date_range(start, end, freq=step)
        return pd.DataFrame(
            {sid: _on_grid(s, grid, step) for sid, s in zip(ids, chosen, strict=True)}, index=grid
        )

    def readings(self, stream_id: str) -> pd.DatetimeIndex | None:
        """When a sampled stream reported (no grid); None for a change-of-value stream, which is
        held between changes and so is never silent."""
        streams = self._read()
        if stream_id not in streams:
            raise MissingStreamError(stream_id)
        stream = streams[stream_id]
        if stream.held_until is not None:
            return None
        return pd.DatetimeIndex(stream.values.dropna().index)


def source_for(root: Path, *, tz: str = "Asia/Qatar") -> ParquetSource | StreamSource:
    """The source a store's series folder needs: per stream when any stream is change of value
    (guest rooms on a GRMS clock beside hourly plant data), else one hourly grid."""
    catalogue = root / "streams.csv"
    if catalogue.exists():
        listed = pd.read_csv(catalogue)
        if "interval" in listed.columns and bool((listed["interval"] == CHANGE_OF_VALUE).any()):
            return StreamSource(root, tz=tz)
    return ParquetSource(root, tz=tz)


_DEFAULT_STEP = cast(pd.Timedelta, pd.Timedelta(hours=1))


def _sampled_step(index: pd.DatetimeIndex) -> pd.Timedelta:
    return infer_step(index) if len(index) >= 2 else _DEFAULT_STEP


def _cov_clock(stamps: pd.DatetimeIndex) -> pd.Timedelta:
    """The clock a file's change-of-value streams are logged on: the shortest gap between any two
    of its stamps (one stream may change only every few ticks; together they show the tick)."""
    unique = np.unique(stamps.as_unit("ns").asi8)
    if len(unique) < 2:
        return _DEFAULT_STEP
    return cast(pd.Timedelta, pd.Timedelta(int(np.diff(unique).min()), unit="ns"))


def _on_grid(stream: _Stream, grid: pd.DatetimeIndex, step: pd.Timedelta) -> pd.Series:
    values = stream.values
    if stream.held_until is not None:
        held = values.reindex(grid, method="ffill")
        return held.where(grid <= stream.held_until)
    steps = int(stream.step / step)
    if steps <= 1:
        return values.reindex(grid)
    return values.reindex(grid, method="ffill", limit=steps - 1)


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
