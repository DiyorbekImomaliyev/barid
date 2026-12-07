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
(a setback, a door interlock) gets an engineering estimate instead. Its fan coil's rated
capacity times its chilled-water valve position says what it delivered in the flagged time
(:func:`fan_coil_cooling`); what a working control would have avoided comes from peers: rooms
of the same kind on other floors whose own spell in the same state (the guest out, the room
unsold, the door open) began and ended in the same hours with no finding of the rule, compared
through the hours after the spell while a room that set back cools down again
(:func:`with_fan_coil_cooling`). Where a meter sees every fan coil on a riser, it scales their
rating-times-valve to what it read.

A teaching zone's case (cooled below its setpoint, or too cold) gets the cooling it received in
the hours of its episodes that no class of its rooms covered: the zone's floor-area share of
each serving unit's own chilled-water meter, summed over those hours. It is the cost of
conditioning empty rooms, read from the meter rather than modelled; how much of it a standby
setting would avoid is the saving estimator's assumption, not this module's.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import cast

import numpy as np
import numpy.typing as npt
import pandas as pd
import relate

from barid.fdd.config import FddConfig
from barid.fdd.context import local_index
from barid.fdd.engine import (
    Estimate,
    FanCoilCooling,
    FaultRecord,
    PeerComparison,
    RunResult,
    UnscheduledCooling,
)
from barid.fdd.episodes import Episode
from barid.fdd.rules import timetabled
from barid.fdd.series import MissingStreamError, SeriesSource
from barid.schema import Label, Rel

__all__ = [
    "BASELINE_DAYS",
    "CHECKED_ROOM_RULES",
    "DOOR_RULE",
    "PEER_MIN",
    "RECOVERY_HOURS",
    "ROOM_RULES",
    "STANDBY_RULES",
    "UNCHECKED_ROOM_REASON",
    "estimate_case",
    "fan_coil_cooling",
    "unscheduled_cooling",
    "with_beyond_record_estimates",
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


_OWN_METERS = f"""
UNWIND $units AS unit
MATCH (u:`{Label.ADDRESSABLE}` {{id: unit}})<-[:`{Rel.METERS}`]-(m:`{Label.METER}`)
WHERE m.stream_id IS NOT NULL AND m.unit = 'kWh_th'
RETURN unit, m.id AS meter, m.stream_id AS stream,
       COLLECT {{
         MATCH (m)-[:`{Rel.HAS_DAY}`]->(d:`{Label.DAY_PROFILE}`) RETURN d.day ORDER BY d.day DESC LIMIT 1
       }} AS last_day
ORDER BY unit, meter
LIMIT 1000
"""
"""Each unit's own chilled-water meter, with the last day the store holds its daily total for."""


def with_beyond_record_estimates(
    db: relate.Connection, records: Sequence[FaultRecord], source: SeriesSource, tz: str
) -> list[FaultRecord]:
    """``records`` with a screening estimate on each case its unit's daily record does not reach.

    A schedule fault on a unit (cooling on a closed day) names no meter in its binding: the saving
    estimator prices it later by comparing the building's daily totals on closed days inside and
    outside the case. A case that began after the last daily total the store holds for the unit's
    own chilled-water meter (a live night, before the day is over and derived) has no day to
    compare, so it gets the screening estimate a metered rule's case gets, on that meter. Every
    case inside the daily record, or on a meter with none, is left as it is, so a store build
    writes what it wrote before.
    """
    wanted = sorted({r.equipment_id for r in records if r.meter is None and r.estimate is None})
    if not wanted:
        return list(records)
    own: dict[str, tuple[str, str, str | None]] = {}
    for row in db.execute(_OWN_METERS, {"units": wanted}).fetchall():
        last = str(row["last_day"][0]) if row["last_day"] else None
        own.setdefault(str(row["unit"]), (str(row["meter"]), str(row["stream"]), last))
    out: list[FaultRecord] = []
    series: dict[str, pd.Series | None] = {}
    for record in records:
        found = own.get(record.equipment_id) if record.meter is None and record.estimate is None else None
        began = local_index(pd.DatetimeIndex([record.case.first_seen]), tz)[0].date().isoformat()
        if found is None or found[2] is None or began <= found[2]:
            out.append(record)
            continue
        meter, stream, _ = found
        if stream not in series:
            try:
                series[stream] = source.load([stream]).iloc[:, 0]
            except MissingStreamError:
                series[stream] = None
        hourly = series[stream]
        estimate = estimate_case(replace(record, meter=meter), hourly, tz) if hourly is not None else None
        out.append(replace(record, estimate=estimate))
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


ROOM_RULES = frozenset(
    {"guest_room_unrented_setback", "guest_room_rented_setback", "guest_room_door_open_cooling"}
)
"""Guest-room rules whose repair stops cooling, so the cooling a working control would not have
used is a saving. A humidity finding is not here: drying a room costs cooling."""
CHECKED_ROOM_RULES = frozenset({"guest_room_rented_setback"})
"""The room rules whose peer estimate held its range against the simulated hotel's truth
(``reports/fdd/hotel_scenarios.md``, "Guest rooms: an engineering estimate"). A card of any other
room rule states no number: the truth only checks the method, it never sets a figure."""
UNCHECKED_ROOM_REASON: Mapping[str, str] = {
    "guest_room_unrented_setback": (
        "no room was unsold with a working setback in the same hours to compare it with, and an unsold "
        "room that is not set back keeps its fresh air too, which no meter splits by room"
    ),
    "guest_room_door_open_cooling": (
        "too few rooms with a working door interlock had their balcony door open in the same hours to "
        "compare it with"
    ),
}
"""Why each room rule outside :data:`CHECKED_ROOM_RULES` cannot be sized from its peers."""
DOOR_RULE = "guest_room_door_open_cooling"
"""The rule whose state is the room's balcony door standing open; a setback rule's state is the
hours it judged the room (rented with the guest out, or unsold and empty, past the delay)."""
RECOVERY_HOURS = 4
"""How long after a spell ends the comparison runs on. A room that set back has warmed, and its fan
coil pays much of the saving back when the guest returns. Measured on the hotel's peers: against
rooms whose guest came back in the same hour, a room that never set back used less for four hours
(about 25, 41, 22 and 10 % of the pay-back), and the same in the fifth (2 %)."""
PEER_MIN = 3
"""Fewer peers than this and a spell is not compared."""
SPELL_SLACK_HOURS = 1
"""A peer's spell may begin and end this many hours either side of the room's."""

_GUEST_FAN_COILS = f"""
MATCH (fl:`{Label.FLOOR}`)-[:`{Rel.HAS_ZONE}`]->(z:`{Label.ZONE}`)
MATCH (z)-[:`{Rel.HAS_ROOM}`]->(g:`{Label.GUEST_ROOM}`)
MATCH (z)<-[:`{Rel.SERVES}`]-(f:`{Label.FCU}`)
MATCH (p:`{Label.POINT}` {{kind: 'chw_valve'}})-[:`{Rel.POINT_OF}`]->(f)
WHERE f.cooling_capacity_kw IS NOT NULL AND p.stream_id IS NOT NULL
RETURN z.id AS zone, fl.id AS floor, g.room_type AS type, coalesce(g.has_balcony, false) AS balcony,
       f.id AS fan_coil, f.cooling_capacity_kw AS kw, p.stream_id AS stream,
       COLLECT {{ MATCH (d:`{Label.POINT}` {{kind: 'door'}})-[:`{Rel.POINT_OF}`]->(g)
                 WHERE d.stream_id IS NOT NULL RETURN d.stream_id ORDER BY d.stream_id LIMIT 1 }} AS door,
       COLLECT {{ MATCH (c:`{Label.COLLECTION}`)-[:`{Rel.HAS_PART}`]->(f)
                 RETURN c.id ORDER BY c.id LIMIT 1 }} AS riser
ORDER BY zone, fan_coil
LIMIT 10000
"""
"""Every guest room's fan coil: its rating, valve stream, riser, floor, room type and balcony door."""
_RISER_METERS = f"""
MATCH (c:`{Label.COLLECTION}`)-[:`{Rel.HAS_PART}`]->(:`{Label.FCU}`)
WITH DISTINCT c
MATCH (m:`{Label.METER}` {{branch: c.id}})
WHERE m.unit = 'kWh_th' AND m.stream_id IS NOT NULL
RETURN c.id AS riser, m.id AS meter, m.stream_id AS stream,
       size(COLLECT {{ MATCH (c)-[:`{Rel.HAS_PART}`]->(f:`{Label.FCU}`) RETURN f.id }}) AS parts
ORDER BY riser, meter
LIMIT 100
"""
"""Each riser's chilled-water meter (the branch it measures) and how many fan coils hang on it."""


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


@dataclass(frozen=True, slots=True)
class _GuestRooms:
    """Every guest room's fan coil, hour by hour: what the peer comparison reads."""

    zones: list[str]
    floors: list[str]
    kinds: list[tuple[str, bool]]
    """Room type and whether it has a balcony."""
    risers: list[str | None]
    kw: npt.NDArray[np.float64]
    cooling: npt.NDArray[np.float64]
    """Rating times valve position (kWh_th in the hour), hours by rooms; NaN without a reading."""
    hours: pd.DatetimeIndex
    doors: list[str | None]


@dataclass(frozen=True, slots=True)
class _Riser:
    factor: float
    meter: str


def _guest_rooms(db: relate.Connection, source: SeriesSource) -> tuple[_GuestRooms, list[str]] | None:
    rows = [dict(r) for r in db.execute(_GUEST_FAN_COILS).fetchall()]
    if not rows:
        return None
    streams = [str(r["stream"]) for r in rows]
    try:
        frame = source.load(streams)
    except MissingStreamError:
        return None
    frame = frame.loc[frame.notna().any(axis=1)]
    kw = np.array([float(r["kw"]) for r in rows])
    rooms = _GuestRooms(
        zones=[str(r["zone"]) for r in rows],
        floors=[str(r["floor"]) for r in rows],
        kinds=[(str(r["type"]), bool(r["balcony"])) for r in rows],
        risers=[str(r["riser"][0]) if r["riser"] else None for r in rows],
        kw=kw,
        cooling=frame[streams].clip(0.0, 100.0).to_numpy(dtype=float) / 100.0 * kw,
        hours=pd.DatetimeIndex(frame.index),
        doors=[str(r["door"][0]) if r["door"] else None for r in rows],
    )
    return rooms, [str(r["fan_coil"]) for r in rows]


def _riser_factors(db: relate.Connection, source: SeriesSource, rooms: _GuestRooms) -> dict[str, _Riser]:
    """One factor per riser meter: what it read over what its fan coils' rating times valve says.

    Only a meter that sees every fan coil on its riser, and nothing else, calibrates them: the
    riser's parts must all be rooms with a valve trend, summed over the hours the meter and every
    valve under it read.
    """
    found: dict[str, _Riser] = {}
    for row in db.execute(_RISER_METERS).fetchall():
        riser = str(row["riser"])
        mine = np.array([r == riser for r in rooms.risers])
        if int(row["parts"]) != int(mine.sum()) or not mine.any():
            continue
        try:
            metered = source.load([str(row["stream"])]).iloc[:, 0]
        except MissingStreamError:
            continue
        read = pd.Series(metered, dtype=float).reindex(rooms.hours).to_numpy()
        cooling = rooms.cooling[:, mine]
        whole = ~np.isnan(read) & ~np.isnan(cooling).any(axis=1)
        rated = float(cooling[whole].sum())
        if whole.any() and rated > 0:
            found[riser] = _Riser(round(float(read[whole].sum()) / rated, 3), str(row["meter"]))
    return found


def _spells(mask: npt.NDArray[np.bool_]) -> list[tuple[int, int]]:
    """The runs of true hours, as (first, last) positions."""
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    firsts, lasts = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1) - 1
    return list(zip(firsts.tolist(), lasts.tolist(), strict=True))


def _hours_of(stamps: pd.DatetimeIndex, hours: pd.DatetimeIndex) -> npt.NDArray[np.intp]:
    at = hours.get_indexer(pd.DatetimeIndex(stamps.floor("h").unique()))
    return at[at >= 0]


def _episode_stamps(episodes: Sequence[Episode]) -> pd.DatetimeIndex:
    stamps: list[pd.Timestamp] = []
    for episode in episodes:
        end = cast("pd.Timestamp", episode.start + pd.Timedelta(minutes=max(episode.minutes, 1.0)))
        stamps += list(pd.date_range(episode.start.floor("h"), end - pd.Timedelta(seconds=1), freq="h"))
    return pd.DatetimeIndex(stamps)


@dataclass(frozen=True, slots=True)
class _RuleSpells:
    """One rule over every guest room, hours by rooms."""

    state: npt.NDArray[np.bool_]
    """The rule's state: the hours it judged the room, or the door open all hour."""
    flagged: npt.NDArray[np.bool_]
    peers: Mapping[int, list[tuple[int, int]]]
    """Spells with no finding of the rule, by their first hour: (room, last hour)."""


def _rule_spells(rule: str, result: RunResult, rooms: _GuestRooms, source: SeriesSource) -> _RuleSpells:
    shape = (len(rooms.hours), len(rooms.zones))
    state, flagged = np.zeros(shape, dtype=bool), np.zeros(shape, dtype=bool)
    where = {zone: i for i, zone in enumerate(rooms.zones)}
    for detection in result.detections:
        i = where.get(detection.binding.equipment_id)
        if detection.binding.rule.id != rule or i is None:
            continue
        flagged[_hours_of(_episode_stamps(detection.episodes), rooms.hours), i] = True
        if rule != DOOR_RULE and detection.judged is not None:
            state[_hours_of(pd.DatetimeIndex(detection.judged), rooms.hours), i] = True
    if rule == DOOR_RULE:
        doors = [(i, d) for i, d in enumerate(rooms.doors) if d is not None]
        try:
            frame = source.load([d for _, d in doors]) if doors else pd.DataFrame()
        except MissingStreamError:
            frame = pd.DataFrame()
        for i, door in doors:
            if door in frame:
                read = pd.Series(frame[door], dtype=float)
                hourly = (read >= 0.5).astype(float).where(read.notna()).resample("h").min()
                state[:, i] = hourly.reindex(rooms.hours).fillna(0.0).to_numpy() >= 1.0
    peers: dict[int, list[tuple[int, int]]] = {}
    for j in range(len(rooms.zones)):
        for a, b in _spells(state[:, j]):
            if not flagged[a : b + 1, j].any():
                peers.setdefault(a, []).append((j, b))
    return _RuleSpells(state, flagged, peers)


def _matched(peers: Mapping[int, list[tuple[int, int]]], allowed: set[int], a: int, b: int) -> list[int]:
    """The allowed rooms with a spell beginning and ending within the slack of hours ``a`` to ``b``."""
    return sorted(
        {
            j
            for start in range(a - SPELL_SLACK_HOURS, a + SPELL_SLACK_HOURS + 1)
            for j, end in peers.get(start, [])
            if j in allowed and abs(end - b) <= SPELL_SLACK_HOURS
        }
    )


def _compare(
    record: FaultRecord, i: int, rooms: _GuestRooms, spells: _RuleSpells, riser: _Riser | None
) -> PeerComparison:
    """One case against its peers, spell by spell (see :class:`barid.fdd.engine.PeerComparison`)."""
    mine = np.zeros(len(rooms.hours), dtype=bool)
    mine[_hours_of(_episode_stamps(record.case.episodes), rooms.hours)] = True
    own = _spells(spells.state[:, i] | spells.flagged[:, i])
    chosen = [(a, b) for a, b in own if mine[a : b + 1].any()]
    starts = [a for a, _ in own]
    factor = riser.factor if riser is not None else 1.0
    side = {
        j
        for j in range(len(rooms.zones))
        if j != i and rooms.floors[j] != rooms.floors[i] and rooms.risers[j] == rooms.risers[i]
    }
    alike = {j for j in side if rooms.kinds[j] == rooms.kinds[i]}
    tiers = (("same type and side", alike), ("same side", side))
    totals = np.zeros(3)
    counts: list[int] = []
    broadest = tiers[0][0]
    for a, b in chosen:
        found = [
            (name, m)
            for name, allowed in tiers
            if len(m := _matched(spells.peers, allowed, a, b)) >= PEER_MIN
        ]
        if not found:
            continue
        name, matched = found[0]
        following = [s for s in starts if s > b]
        last = min(b + RECOVERY_HOURS, (following[0] - 1) if following else len(rooms.hours) - 1)
        used = rooms.cooling[a : last + 1, i]
        if np.isnan(used).all():
            continue
        theirs = rooms.cooling[a : last + 1, matched] / rooms.kw[matched] * rooms.kw[i]
        gaps = np.where(np.isnan(used)[:, None] | np.isnan(theirs), 0.0, used[:, None] - theirs)
        totals += np.quantile(gaps.sum(axis=0) * factor, [0.25, 0.5, 0.75])
        counts.append(len(matched))
        if name != tiers[0][0]:
            broadest = name
    enough = bool(chosen) and 2 * len(counts) >= len(chosen)
    low, mid, high = (round(max(float(t), 0.0), 1) for t in totals)
    return PeerComparison(
        kwh=mid if enough else None,
        low_kwh=low if enough else None,
        high_kwh=high if enough else None,
        spells=len(chosen),
        compared=len(counts),
        peers=int(np.median(counts)) if counts else 0,
        alike=broadest,
        calibration=riser.factor if riser is not None else None,
        meter=riser.meter if riser is not None else None,
    )


def with_fan_coil_cooling(
    db: relate.Connection, records: Sequence[FaultRecord], result: RunResult, source: SeriesSource
) -> list[FaultRecord]:
    """``records`` with the fan coil's cooling, and what peers say of it, on each guest-room case
    whose repair stops cooling.

    The rating comes from the fan coil's node and the valve from its stream; a room without either
    keeps no number, and its card says why. Each case is set against rooms whose control worked
    over the same hours (:func:`_compare`), with the fan coils calibrated to their riser's meter.
    """
    if not any(r.rule.id in ROOM_RULES for r in records):
        return list(records)
    found = _guest_rooms(db, source)
    if found is None:
        return list(records)
    rooms, fan_coils = found
    risers = _riser_factors(db, source, rooms)
    where = {zone: i for i, zone in enumerate(rooms.zones)}
    by_rule: dict[str, _RuleSpells] = {}
    out: list[FaultRecord] = []
    for record in records:
        i = where.get(record.equipment_id)
        if record.rule.id not in ROOM_RULES or i is None:
            out.append(record)
            continue
        if record.rule.id not in by_rule:
            by_rule[record.rule.id] = _rule_spells(record.rule.id, result, rooms, source)
        valve = pd.Series(rooms.cooling[:, i] / rooms.kw[i] * 100.0, index=rooms.hours)
        cooling = fan_coil_cooling(record, valve, capacity_kw=float(rooms.kw[i]), fan_coil=fan_coils[i])
        if cooling is not None:
            riser = rooms.risers[i]
            meter = risers.get(riser) if riser else None
            compared = _compare(record, i, rooms, by_rule[record.rule.id], meter)
            cooling = replace(cooling, peers=compared)
        out.append(replace(record, fan_coil=cooling))
    return out
