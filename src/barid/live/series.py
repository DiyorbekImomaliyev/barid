"""The series the rules read on the live path: the folder's Parquet, held in memory and appended to.

Fault detection reads a store's series through :class:`barid.fdd.series.ParquetSource`, which
pivots every Parquet file under the folder onto one hourly grid. Reading the folder again for
every closed window would cost seconds, so this holds the same wide frame and adds each
segment as it is written; :meth:`LiveSeries.source` then hands the rules exactly what a
``ParquetSource`` over the folder would give, cut at the watermark (tests hold the two equal).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from barid.fdd.series import FrameSource, StreamSource, source_for

__all__ = ["LiveSeries", "LiveSeriesError", "instant"]


class LiveSeriesError(RuntimeError):
    """A series folder the live path cannot hold in memory."""


def instant(stamp: object) -> dt.datetime:
    """A pandas or NumPy time as a ``datetime`` (a missing one is an error)."""
    out = pd.Timestamp(stamp)  # pyright: ignore[reportArgumentType]
    if pd.isna(out):
        msg = f"not a time: {stamp!r}"
        raise TypeError(msg)
    return out.to_pydatetime()


def _wide(long: pd.DataFrame) -> pd.DataFrame:
    frame = long.assign(stream_id=long["stream_id"].astype(str))
    wide = frame.pivot_table(index="timestamp", columns="stream_id", values="value", aggfunc="mean")
    wide.columns = pd.Index([str(c) for c in wide.columns])
    return wide.astype(float)


class LiveSeries:
    def __init__(self, root: Path, *, tz: str) -> None:
        if isinstance(source_for(root, tz=tz), StreamSource):
            msg = (
                f"{root} holds change-of-value streams (a hotel's guest rooms); the live path reads "
                "sampled series on one grid (the campus)"
            )
            raise LiveSeriesError(msg)
        files = sorted(root.rglob("*.parquet"))
        if not files:
            msg = f"no Parquet series under {root}"
            raise LiveSeriesError(msg)
        self.tz = tz
        self._wide = _wide(
            pd.concat([pd.read_parquet(f, columns=["timestamp", "stream_id", "value"]) for f in files])
        ).sort_index()

    def append(self, long: pd.DataFrame) -> None:
        """Add readings (long form); the gate guarantees none is already held."""
        if len(long):
            self._wide = self._wide.combine_first(_wide(long))

    def source(self, until: dt.datetime, *, since: dt.datetime | None = None) -> FrameSource:
        """Every reading before ``until`` (and from ``since``), as the rules' series source."""
        index = pd.DatetimeIndex(self._wide.index)
        keep = index < pd.Timestamp(until)
        if since is not None:
            keep &= index >= pd.Timestamp(since)
        return FrameSource(self._wide.loc[keep], tz=self.tz)

    def _present(self) -> tuple[pd.DatetimeIndex, list[str], np.ndarray]:
        values = self._wide.to_numpy(dtype=float)
        return pd.DatetimeIndex(self._wide.index), [str(c) for c in self._wide.columns], ~np.isnan(values)

    def last_readings(self) -> dict[str, dt.datetime]:
        """Each stream's latest reading."""
        index, columns, present = self._present()
        if not len(index):
            return {}
        rows = len(index) - 1 - np.argmax(present[::-1], axis=0)
        return {
            stream: instant(index[int(row)])
            for stream, row, any_value in zip(columns, rows, present.any(axis=0), strict=True)
            if any_value
        }

    def intervals(self) -> dict[str, dt.timedelta]:
        """Each stream's own clock: the commonest step between its last 200 rows."""
        index, columns, present = self._present()
        stamps = index[-200:].as_unit("ns").asi8
        out: dict[str, dt.timedelta] = {}
        for j, stream in enumerate(columns):
            steps = np.diff(stamps[present[-200:, j]])
            if not len(steps):
                out[stream] = dt.timedelta(hours=1)
                continue
            values, counts = np.unique(steps, return_counts=True)
            out[stream] = dt.timedelta(microseconds=int(values[int(np.argmax(counts))]) // 1000)
        return out

    def keys_since(self, since: dt.datetime) -> set[tuple[str, dt.datetime]]:
        """(stream, time) of every reading from ``since``: what a resend could duplicate."""
        index, columns, present = self._present()
        keep = index >= pd.Timestamp(since)
        recent = index[keep]
        rows, cols = np.nonzero(present[keep])
        return {(columns[int(c)], instant(recent[int(r)])) for r, c in zip(rows, cols, strict=True)}
