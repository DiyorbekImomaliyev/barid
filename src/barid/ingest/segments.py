"""Durable files: accepted readings as Parquet segments, refused ones as dead letters with a reason.

Readings are the source of truth and the graph is derived from them (ADR 0002), so a reading is
acknowledged to the broker only once it is in a file that survives a crash. Every file is written
the same way: to ``<name>.tmp``, flushed and fsynced, renamed into place, and the folder fsynced.
A ``.tmp`` left by a crash was never acknowledged, so :meth:`Segments.recover` deletes it and the
broker (or the replay) delivers those messages again.

Segments sit in ``<series>/live/`` beside the store's committed series, in the same long form
(``timestamp``, ``stream_id``, ``value``), so the fault rules read them as they read any series.
Each records the feed position it reaches (a replay file's line), so a restart resumes after it.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from barid.ingest.gate import Gated, letter_digest
from barid.ingest.wire import Reading
from barid.obs import log

__all__ = ["DeadLetters", "Segments", "durable_write", "next_seq"]

_SEQ = re.compile(r"^(\d{6})\.(parquet|jsonl)$")
_POSITION = b"barid.position"
_SOURCE = b"barid.source"


def durable_write(path: Path, data: bytes) -> Path:
    """Write ``data`` to ``path`` so that after a crash it is either whole or absent."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)
    _fsync_dir(path.parent)
    return path


def _fsync_dir(folder: Path) -> None:
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def next_seq(*folders: Path) -> int:
    """The number the next flush's files take, after every file in ``folders``."""
    found = [int(m.group(1)) for f in folders if f.is_dir() for p in f.iterdir() if (m := _SEQ.match(p.name))]
    return max(found, default=0) + 1


class Segments:
    """The live feed's accepted readings, one Parquet file per flush."""

    def __init__(self, folder: Path, *, tz: str) -> None:
        self.folder = folder
        self.tz = tz

    def recover(self) -> list[Path]:
        """Delete files a crash left half written; their messages were never acknowledged."""
        removed = sorted(self.folder.glob("*.tmp")) if self.folder.is_dir() else []
        for path in removed:
            path.unlink()
            log("ingest.recovered", level="warning", removed=path.name)
        return removed

    def files(self) -> list[Path]:
        return sorted(self.folder.glob("*.parquet")) if self.folder.is_dir() else []

    def write(self, readings: Sequence[Reading], *, seq: int, position: int | None, source: str = "") -> Path:
        """Write one flush's segment, which commits the flush: its dead letters count only beside it.

        A flush that accepted nothing still writes an empty segment, to record how far ``source``
        (a replay file) has been read.
        """
        ordered = sorted(readings, key=lambda r: (r.at, r.stream))
        table = pa.table(
            {
                "timestamp": pa.array(
                    pd.DatetimeIndex([r.at for r in ordered], tz=self.tz).tz_convert(self.tz).as_unit("us"),
                    type=pa.timestamp("us", tz=self.tz),
                ),
                "stream_id": pa.array([r.stream for r in ordered], type=pa.string()),
                "value": pa.array([r.value for r in ordered], type=pa.float64()),
            }
        ).replace_schema_metadata(
            {_POSITION: str(-1 if position is None else position).encode(), _SOURCE: source.encode()}
        )
        sink = pa.BufferOutputStream()
        pq.write_table(table, sink)
        return durable_write(self.folder / f"{seq:06d}.parquet", sink.getvalue().to_pybytes())

    def committed(self) -> set[int]:
        """The flushes that completed: those with a segment."""
        return {int(m.group(1)) for p in self.files() if (m := _SEQ.match(p.name))}

    def read(self) -> pd.DataFrame:
        """Every segment in long form, oldest first."""
        files = self.files()
        if not files:
            return pd.DataFrame(
                {
                    "timestamp": pd.DatetimeIndex([], tz=self.tz),
                    "stream_id": pd.Series([], dtype=str),
                    "value": pd.Series([], dtype=float),
                }
            )
        return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)

    def position(self, source: str) -> int | None:
        """How far the durable segments have read ``source``, or None (never, or a broker)."""
        positions = [
            int(meta.get(_POSITION, b"-1").decode())
            for f in self.files()
            if (meta := pq.read_schema(f).metadata or {}).get(_SOURCE, b"").decode() == source
        ]
        best = max(positions, default=-1)
        return None if best < 0 else best


class DeadLetters:
    """Messages kept aside with the reason: ``rejects/`` (refused) and ``late/`` (beyond lateness)."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def write(self, items: Sequence[Gated], *, seq: int) -> Path | None:
        if not items:
            return None
        lines = [
            json.dumps(
                {
                    "reason": item.reason,
                    "topic": item.delivery.topic if item.delivery else None,
                    "payload": item.delivery.payload.decode(errors="replace") if item.delivery else None,
                    "sha256": letter_digest(item.delivery) if item.delivery else None,
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            for item in items
        ]
        return durable_write(self.folder / f"{seq:06d}.jsonl", ("\n".join(lines) + "\n").encode())

    def recover(self, committed: set[int]) -> list[Path]:
        """Delete what a crash left: half-written files, and letters of a flush whose segment never landed
        (the flush was not acknowledged, so its messages come again)."""
        if not self.folder.is_dir():
            return []
        removed = sorted(self.folder.glob("*.tmp"))
        removed += [
            p
            for p in sorted(self.folder.glob("*.jsonl"))
            if (m := _SEQ.match(p.name)) and int(m.group(1)) not in committed
        ]
        for path in removed:
            path.unlink()
        return removed

    def count(self) -> int:
        if not self.folder.is_dir():
            return 0
        return sum(len(p.read_text().splitlines()) for p in sorted(self.folder.glob("*.jsonl")))

    def digests(self) -> set[str]:
        """The fingerprints of every message kept aside, so a resent one counts as a duplicate."""
        return {str(item["sha256"]) for item in self.items() if item.get("sha256")}

    def items(self) -> list[dict[str, str | None]]:
        if not self.folder.is_dir():
            return []
        return [
            json.loads(line)
            for p in sorted(self.folder.glob("*.jsonl"))
            for line in p.read_text().splitlines()
        ]
