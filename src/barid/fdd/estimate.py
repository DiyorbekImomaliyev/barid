"""Screening estimates of the chilled water a fault case cost, from the meter on its own branch.

Only equipment with its own chilled-water meter gets a number: the meter's use in the case's
flagged hours, less what the same meter used in the same local hours over the 28 days before
the case began. The median of those hours is the central baseline; the 75th and 25th
percentiles give the low and high ends. Each flagged hour counts once, and the sum is clamped
at zero. Weather differences between the case and the 28 days before it are not modelled,
which is one reason these are estimates, not measurements: only M&V (:mod:`barid.mv`) turns a
saving into a measured one.

No meter sees one guest room, and a guest-room fault can move load between branches with
opposite signs (with the PMS link down, the corridor unit treats more air while the risers carry
less), so a share of a riser meter would mislead. A guest-room case whose repair stops cooling
(a setback, a door interlock) gets an engineering estimate instead: its fan coil's rated
capacity times its chilled-water valve position over the flagged time (:func:`fan_coil_cooling`);
the share of it the repair avoids is :data:`ROOM_SAVED`.

A teaching zone's case (cooled below its setpoint, or too cold) gets the cooling it received in
the hours of its episodes that no class of its rooms covered: the zone's floor-area share of
each serving unit's own chilled-water meter, summed over those hours. It is the cost of
conditioning empty rooms, read from the meter rather than modelled; how much of it a standby
setting would avoid is the saving estimator's assumption, not this module's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import cast

import numpy as np
import pandas as pd
import relate

from barid.fdd.config import FddConfig
from barid.fdd.context import local_index
from barid.fdd.engine import Estimate, FanCoilCooling, FaultRecord, RunResult, UnscheduledCooling
from barid.fdd.rules import timetabled
from barid.fdd.series import MissingStreamError, SeriesSource
from barid.schema import Label, Rel

__all__ = [
    "BASELINE_DAYS",
    "ROOM_SAVED",
    "STANDBY_RULES",
    "VALVE_RANGE",
    "estimate_case",
    "fan_coil_cooling",
    "unscheduled_cooling",
    "with_estimates",
    "with_fan_coil_cooling",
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


ROOM_SAVED: dict[str, tuple[float, float, float]] = {
    "guest_room_unrented_setback": (0.7, 0.5, 0.9),
    "guest_room_rented_setback": (0.7, 0.5, 0.9),
    "guest_room_door_open_cooling": (1.0, 1.0, 1.0),
}
"""Guest-room rules whose repair stops cooling, with the share of a flagged hour's fan-coil cooling
the repair avoids (central, low, high). A setback avoids what the campus assumes a standby setting
avoids in an empty room (``barid.agent.savings.STANDBY_FRACTION`` and its range); a working door
interlock stops the fan coil, so all of it. A humidity finding is not here: drying a room costs
cooling."""
VALVE_RANGE = (0.7, 1.3)
"""Coil output as a share of rated capacity times valve position, low and high: an uncalibrated
valve's characteristic and a coil's part-load output can each move it by about a third."""

_FAN_COILS = f"""
UNWIND $zones AS zone
MATCH (:`{Label.ZONE}` {{id: zone}})<-[:`{Rel.SERVES}`]-(f:`{Label.FCU}`)
MATCH (p:`{Label.POINT}` {{kind: 'chw_valve'}})-[:`{Rel.POINT_OF}`]->(f)
WHERE f.cooling_capacity_kw IS NOT NULL AND p.stream_id IS NOT NULL
RETURN zone, f.id AS fan_coil, f.cooling_capacity_kw AS kw, p.stream_id AS stream
ORDER BY zone, fan_coil
LIMIT 10000
"""
"""Per guest-room zone, its fan coil's rating and the stream of its chilled-water valve."""


def _hour_shares(record: FaultRecord) -> pd.Series:
    """Each hour a case touched, with the share of it the case flagged (an episode runs its minutes)."""
    shares: dict[pd.Timestamp, float] = {}
    for episode in record.case.episodes:
        start = episode.start
        end = cast("pd.Timestamp", start + pd.Timedelta(minutes=episode.minutes))
        hour = cast("pd.Timestamp", start.floor("h"))
        while hour < end:
            following = cast("pd.Timestamp", hour + pd.Timedelta(hours=1))
            covered = (min(end, following) - max(start, hour)).total_seconds() / 3600.0
            shares[hour] = shares.get(hour, 0.0) + covered
            hour = following
    return pd.Series(shares, dtype=float).sort_index()


def fan_coil_cooling(
    record: FaultRecord, valve: pd.Series, *, capacity_kw: float, fan_coil: str
) -> FanCoilCooling | None:
    """The cooling a guest room's fan coil delivered in a case's flagged time (kWh_th), or None.

    ``valve`` is its hourly chilled-water valve position (%): each flagged hour delivers the rated
    capacity times the valve's share, times the part of the hour the case flagged. None when no
    flagged hour has a valve reading.
    """
    shares = _hour_shares(record)
    hourly = valve.dropna()
    hours = pd.DatetimeIndex(shares.index).intersection(pd.DatetimeIndex(hourly.index))
    if not len(hours):
        return None
    share = shares.reindex(hours).to_numpy()
    opening = hourly.reindex(hours).clip(0.0, 100.0).to_numpy() / 100.0
    return FanCoilCooling(
        kwh=round(float(np.sum(opening * capacity_kw * share)), 1),
        hours=round(float(np.sum(share)), 1),
        fan_coil=fan_coil,
        capacity_kw=capacity_kw,
    )


def with_fan_coil_cooling(
    db: relate.Connection, records: Sequence[FaultRecord], source: SeriesSource
) -> list[FaultRecord]:
    """``records`` with the fan coil's cooling on each guest-room case whose repair stops cooling.

    The rating comes from the fan coil's node and the valve from its stream; a room without either
    keeps no number, and its card says why.
    """
    zones = sorted({r.equipment_id for r in records if r.rule.id in ROOM_SAVED})
    if not zones:
        return list(records)
    coils = {
        str(row["zone"]): (str(row["fan_coil"]), float(row["kw"]), str(row["stream"]))
        for row in db.execute(_FAN_COILS, {"zones": zones}).fetchall()
    }
    wanted = sorted({stream for _, _, stream in coils.values()})
    try:
        frame = source.load(wanted) if wanted else pd.DataFrame()
    except MissingStreamError:
        frame = pd.DataFrame()
    out: list[FaultRecord] = []
    for record in records:
        coil = coils.get(record.equipment_id) if record.rule.id in ROOM_SAVED else None
        if coil is None or coil[2] not in frame:
            out.append(record)
            continue
        fan_coil, kw, stream = coil
        valve = pd.Series(frame[stream], dtype=float)
        out.append(
            replace(record, fan_coil=fan_coil_cooling(record, valve, capacity_kw=kw, fan_coil=fan_coil))
        )
    return out
