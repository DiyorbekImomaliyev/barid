"""Silent streams: a point or meter that stops reporting for longer than the gap threshold.

A rule cannot judge what a stream does not say, so a silent stream is a finding of its own, a
``DataGap``, never a fault of the equipment. Silence is judged on each stream's own record: a
run of missing samples between two readings (resolved), or no reading from a stream's last one
to the end of the data the run saw (open). Change-of-value streams (occupancy, doors, set
points) are held between changes by the source and are never silent; time before a stream's
first reading is not judged.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import cast

import pandas as pd
import relate

from barid.fdd.config import FddConfig
from barid.fdd.modes import infer_step
from barid.fdd.series import MissingStreamError, SeriesSource, StreamSource
from barid.schema import Label, Rel

__all__ = ["GAP_RULE", "Gap", "StreamRef", "find_gaps", "stream_refs"]

GAP_RULE = "stream_data_gap"

_POINTS = f"""
MATCH (p:`{Label.POINT}`) WHERE p.stream_id IS NOT NULL
OPTIONAL MATCH (p)-[:`{Rel.POINT_OF}`]->(x)
RETURN p.id AS node, p.stream_id AS stream, 'point' AS kind,
       head(collect(x.id)) AS target, head(collect(labels(x))) AS labels
ORDER BY node LIMIT 200000
"""
_METERS = f"""
MATCH (m:`{Label.METER}`)
RETURN m.id AS node, m.id AS stream, 'meter' AS kind, m.id AS target, labels(m) AS labels
ORDER BY node LIMIT 200000
"""
_ON_TARGETS = frozenset(
    {
        "CoolingPlant",
        "ETS",
        "Chiller",
        "ThermalStorage",
        "AHU",
        "VAV",
        "FCU",
        "MAU",
        "Equipment",
        "Zone",
        "Meter",
    }
)
"""What a DataGap may sit ON (queries/checks/undeclared_endpoints): equipment, a zone or a meter."""


@dataclass(frozen=True, slots=True)
class StreamRef:
    node: str
    """The Point or Meter id."""
    stream: str
    kind: str
    """``point`` or ``meter``."""
    on: str | None
    """The equipment, zone or meter a gap sits ON, when the graph allows one."""
    on_label: str | None = None
    """Its label (the one of :data:`_ON_TARGETS` it carries)."""


@dataclass(frozen=True, slots=True)
class Gap:
    ref: StreamRef
    start: pd.Timestamp
    """The first sample the stream should have sent and did not."""
    end: pd.Timestamp
    """The reading that ended the silence, or (still silent) the end of the last sample the run saw."""
    open: bool

    @property
    def hours(self) -> float:
        return round((self.end - self.start).total_seconds() / 3600.0, 2)

    @property
    def id(self) -> str:
        return f"{GAP_RULE}:{self.ref.node}:{self.start:%Y%m%dT%H%M}"


def stream_refs(db: relate.Connection) -> list[StreamRef]:
    """Every point stream and meter in the graph."""
    refs: list[StreamRef] = []
    for statement in (_POINTS, _METERS):
        for row in db.execute(statement).fetchall():
            labels = {str(label) for label in (row["labels"] or [])}
            allowed = sorted(labels & _ON_TARGETS)
            on = str(row["target"]) if row["target"] is not None and allowed else None
            refs.append(
                StreamRef(
                    str(row["node"]), str(row["stream"]), str(row["kind"]), on, allowed[0] if on else None
                )
            )
    return refs


def _silences(
    stamps: pd.DatetimeIndex, horizon: pd.Timestamp, min_hours: float
) -> list[tuple[pd.Timestamp, pd.Timestamp, bool]]:
    if len(stamps) < 2:
        return []
    step = infer_step(stamps)
    least = pd.Timedelta(hours=min_hours)
    out: list[tuple[pd.Timestamp, pd.Timestamp, bool]] = []
    readings = [cast(pd.Timestamp, s) for s in stamps]
    for before, after in pairwise(readings):
        if after - before - step >= least:
            out.append((before + step, after, False))
    last = readings[-1]
    if horizon - last >= least:
        out.append((last + step, horizon + step, True))
    return out


def _readings(source: SeriesSource, stream: str) -> pd.DatetimeIndex | None:
    if isinstance(source, StreamSource):
        return source.readings(stream)
    return pd.DatetimeIndex(source.load([stream]).iloc[:, 0].dropna().index)


def find_gaps(
    db: relate.Connection, source: SeriesSource, config: FddConfig, *, refs: Sequence[StreamRef] | None = None
) -> tuple[list[Gap], int]:
    """Silent spans of every stream the source holds, and how many graph streams it holds none of."""
    observed: list[tuple[StreamRef, pd.DatetimeIndex]] = []
    missing = 0
    for ref in refs if refs is not None else stream_refs(db):
        try:
            stamps = _readings(source, ref.stream)
        except MissingStreamError:
            missing += 1
            continue
        if stamps is not None and len(stamps):
            observed.append((ref, stamps))
    if not observed:
        return [], missing
    horizon = max(cast(pd.Timestamp, stamps[-1]) for _, stamps in observed)
    gaps = [
        Gap(ref, start, end, is_open)
        for ref, stamps in observed
        for start, end, is_open in _silences(stamps, horizon, config.stream.gap_hours)
    ]
    return gaps, missing
