"""Screening estimates of the chilled water a fault case cost, from the meter on its own branch.

Only equipment with its own chilled-water meter gets a number: the meter's use in the case's
flagged hours, less what the same meter used in the same local hours over the 28 days before
the case began. The median of those hours is the central baseline; the 75th and 25th
percentiles give the low and high ends. Each flagged hour counts once, and the sum is clamped
at zero. Weather differences between the case and the 28 days before it are not modelled,
which is one reason these are estimates, not measurements: only M&V (:mod:`barid.mv`) turns a
saving into a measured one.

A guest-room finding gets none. No meter sees one room, and a guest-room fault can move load
between branches with opposite signs (with the PMS link down, the corridor unit treats more
air while the risers carry less), so a share of a riser meter would mislead.

A teaching zone's case (cooled below its setpoint, or too cold) gets the cooling it received in
the hours of its episodes that no class of its rooms covered: the zone's floor-area share of
each serving unit's own chilled-water meter, summed over those hours. It is the cost of
conditioning empty rooms, read from the meter rather than modelled; how much of it a standby
setting would avoid is the saving estimator's assumption, not this module's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

import numpy as np
import pandas as pd
import relate

from barid.fdd.config import FddConfig
from barid.fdd.context import local_index
from barid.fdd.engine import Estimate, FaultRecord, RunResult, UnscheduledCooling
from barid.fdd.rules import timetabled
from barid.fdd.series import MissingStreamError, SeriesSource
from barid.schema import Label, Rel

__all__ = [
    "BASELINE_DAYS",
    "STANDBY_RULES",
    "estimate_case",
    "unscheduled_cooling",
    "with_estimates",
    "with_unscheduled_cooling",
]

BASELINE_DAYS = 28

STANDBY_RULES = frozenset({"zone_overcooled_unscheduled", "zone_too_cold"})
"""Zone rules whose fix is standby while no class is on: their cases get the cooling of those hours."""
_TIMETABLE_RULE = "zone_overcooled_unscheduled"
"""The rule whose binding carries a zone's timetable (its rooms' slots, the terms, Ramadan)."""

_UNIT_METERS = f"""
UNWIND $zones AS zone
MATCH (z:`{Label.ZONE}` {{id: zone}})
MATCH (unit) (()-[:`{Rel.FEEDS}`|`{Rel.SERVES}`]->()){{1,2}} (z)
WHERE unit:`{Label.AHU}` OR unit:`{Label.FCU}`
MATCH (m:`{Label.METER}`)-[:`{Rel.METERS}`]->(unit)
WHERE m.stream_id IS NOT NULL AND m.unit = 'kWh_th'
WITH DISTINCT zone, z, unit, m
RETURN zone, m.id AS meter, m.stream_id AS stream, z.area_m2 AS area, COLLECT {{
  MATCH (unit) (()-[:`{Rel.FEEDS}`|`{Rel.SERVES}`]->()){{1,2}} (s:`{Label.ZONE}`)
  WITH DISTINCT s
  RETURN coalesce(s.area_m2, 0.0)
}} AS served
ORDER BY zone, meter
LIMIT 1000
"""
"""Per zone, the chilled-water meter of each unit serving it and the floor areas that unit serves."""


def _flagged_hours(record: FaultRecord) -> pd.DatetimeIndex:
    hours: set[pd.Timestamp] = set()
    for episode in record.case.episodes:
        hours.update(pd.date_range(episode.start.floor("h"), episode.end.floor("h"), freq="h"))
    return pd.DatetimeIndex(sorted(hours))


def estimate_case(record: FaultRecord, meter: pd.Series, tz: str) -> Estimate | None:
    """The chilled water above the meter's same-hour baseline over a case's flagged hours."""
    if record.meter is None:
        return None
    hourly = meter.dropna()
    flagged = pd.DatetimeIndex(_flagged_hours(record).intersection(pd.DatetimeIndex(hourly.index)))
    if not len(flagged):
        return None
    local = local_index(pd.DatetimeIndex(hourly.index), tz)
    begin = local_index(pd.DatetimeIndex([record.case.first_seen]), tz)[0].normalize()
    window = (local >= begin - pd.Timedelta(days=BASELINE_DAYS)) & (local < begin)
    before = pd.Series(hourly.to_numpy()[window], index=local[window].hour)
    if before.empty:
        return None
    hours = local_index(flagged, tz).hour
    use = hourly.reindex(flagged).to_numpy()
    totals: dict[float, float] = {}
    for q in (0.25, 0.5, 0.75):
        base = before.groupby(level=0).quantile(q).reindex(hours).to_numpy()
        totals[q] = max(float(np.nansum(use - base)), 0.0)
    return Estimate(
        kwh=round(totals[0.5], 1),
        low_kwh=round(totals[0.75], 1),
        high_kwh=round(totals[0.25], 1),
        meter=record.meter,
        hours=len(flagged),
        method=(
            f"screening estimate on simulated data: {record.meter} over the {len(flagged)} flagged hours, "
            f"less the median of the same local hours in the {BASELINE_DAYS} days before the case "
            "(25th-75th percentile baselines give the range)"
        ),
    )


def with_estimates(records: Sequence[FaultRecord], source: SeriesSource, tz: str) -> list[FaultRecord]:
    """``records`` with an estimate on each one whose equipment has its own meter."""
    meters: dict[str, pd.Series | None] = {}
    out: list[FaultRecord] = []
    for record in records:
        if record.meter is None:
            out.append(record)
            continue
        if record.meter not in meters:
            try:
                meters[record.meter] = source.load([record.meter]).iloc[:, 0]
            except MissingStreamError:
                meters[record.meter] = None
        series = meters[record.meter]
        found = estimate_case(record, series, tz) if series is not None else None
        out.append(replace(record, estimate=found))
    return out


def unscheduled_cooling(
    record: FaultRecord,
    meters: Sequence[tuple[pd.Series, str, float]],
    params: Mapping[str, object],
    config: FddConfig,
    tz: str,
) -> UnscheduledCooling:
    """The cooling a zone case received in its flagged hours that no class of its rooms covered.

    ``meters`` are the serving units' hourly chilled-water series (kWh_th) with their ids and the
    zone's share of each; ``params`` carry the zone's timetable.
    """
    flagged = _flagged_hours(record)
    empty = flagged[~timetabled(params, local_index(flagged, tz), tz, config)]
    kwh = 0.0
    counted: set[pd.Timestamp] = set()
    for series, _, share in meters:
        hours = empty.intersection(pd.DatetimeIndex(series.dropna().index))
        counted.update(hours)
        kwh += float(series.reindex(hours).sum()) * share
    return UnscheduledCooling(
        kwh=round(kwh, 1),
        hours=len(counted),
        meter=", ".join(meter for _, meter, _ in meters),
        share=round(sum(share for _, _, share in meters), 4),
    )


def with_unscheduled_cooling(
    db: relate.Connection,
    records: Sequence[FaultRecord],
    result: RunResult,
    source: SeriesSource,
    *,
    config: FddConfig,
    tz: str,
) -> list[FaultRecord]:
    """``records`` with the unscheduled cooling on each teaching-zone case whose unit has a meter.

    A zone counts as a teaching zone when the unscheduled-overcooling rule bound it: that binding
    carries the timetable that says which hours were empty.
    """
    timetables = {
        d.binding.equipment_id: d.binding.params
        for d in result.detections
        if d.binding.rule.id == _TIMETABLE_RULE
    }
    zones = sorted({r.equipment_id for r in records if r.rule.id in STANDBY_RULES} & set(timetables))
    if not zones:
        return list(records)
    shares: dict[str, list[tuple[str, str, float]]] = {}
    for row in db.execute(_UNIT_METERS, {"zones": zones}).fetchall():
        served = sum(float(a) for a in row["served"])
        if row["area"] and served > 0:
            share = float(row["area"]) / served
            shares.setdefault(str(row["zone"]), []).append((str(row["meter"]), str(row["stream"]), share))
    wanted = sorted({stream for found in shares.values() for _, stream, _ in found})
    try:
        frame = source.load(wanted) if wanted else pd.DataFrame()
    except MissingStreamError:
        frame = pd.DataFrame()
    out: list[FaultRecord] = []
    for record in records:
        found = [
            (pd.Series(frame[stream], dtype=float), meter, share)
            for meter, stream, share in shares.get(record.equipment_id, [])
            if stream in frame
        ]
        if record.rule.id not in STANDBY_RULES or not found:
            out.append(record)
            continue
        cooling = unscheduled_cooling(record, found, timetables[record.equipment_id], config, tz)
        out.append(replace(record, cooling=cooling))
    return out
