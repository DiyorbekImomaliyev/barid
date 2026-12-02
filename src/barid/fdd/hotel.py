"""Run the rules on the hotel twin, and score them against its planted faults (H1 to H8).

Each planted fault has one rule meant to find it. A guest-room rule is scored per room-night
(a room from noon to the next noon, the hotel's check-out time), every other rule per
equipment-day (each unit it judges has its own chilled-water meter). For each fault: found or
missed, time from its start to the first alarm, the share of its room-nights or days alarmed,
false alarms (alarmed units outside the fault) per 1,000 units judged outside it, and
precision. The ground truth is the twin's own file (``reports/twin/hotel_ground_truth.json``);
nothing here imports the simulator.

No threshold is tuned on the period it is scored on. The guest-room thresholds are the
standard's (ASHRAE 90.1-2019 addendum bk); the humidity and function-room allowances are fixed
proposals; the two rules that learn a unit's own baseline read it from the unit's first eight
weeks of data (2024), before every planted fault, and judge only after it.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import relate

from barid.fdd.config import FddConfig, WeatherThresholds
from barid.fdd.engine import Detection, FaultRecord, RunResult, fault_records, run_rules
from barid.fdd.estimate import with_estimates, with_fan_coil_cooling
from barid.fdd.expected import local_stamp
from barid.fdd.rules import rules_for
from barid.fdd.series import SeriesSource
from barid.schema import Label, Rel

__all__ = [
    "TARGET_RULE",
    "FaultScore",
    "HotelEvaluation",
    "Truth",
    "evaluate_hotel",
    "hotel_config",
    "load_truth",
    "run_hotel",
    "summarise_hotel",
]

Unit = tuple[str, dt.date]

TARGET_RULE: Mapping[str, str] = {
    "pms_link_down": "guest_room_unrented_setback",
    "rented_setback_delay": "guest_room_rented_setback",
    "ballroom_schedule_override": "function_space_unbooked_cooling",
    "stuck_heating_valve": "ahu_simultaneous_heating_cooling",
    "night_air_reduction_lost": "mau_reduction_lost",
    "low_delta_t": "ets_low_delta_t",
    "dehumidify_disabled": "guest_room_humidity_high",
    "door_interlock_failed": "guest_room_door_open_cooling",
}
"""The rule meant to find each kind of planted fault."""

THRESHOLDS_FROM: Mapping[str, str] = {
    "guest_room_unrented_setback": "standard (ASHRAE 90.1-2019 addendum bk)",
    "guest_room_rented_setback": "standard (ASHRAE 90.1-2019 addendum bk)",
    "function_space_unbooked_cooling": "fixed allowance (2 h before, 1 h after a booking)",
    "ahu_simultaneous_heating_cooling": "APAR tolerances; development period (first 8 weeks)",
    "mau_reduction_lost": "development period (first 8 weeks)",
    "ets_low_delta_t": "fixed (design delta-T less 2 K)",
    "guest_room_humidity_high": "fixed proposal (65 % alarm for 4 h)",
    "guest_room_door_open_cooling": "APAR valve tolerance",
}

NIGHT_SHIFT = pd.Timedelta(hours=12)
"""A room-night runs from noon to the next noon, the hotel's check-out time."""

_GUEST_ZONES = f"""
MATCH (f:`{Label.FLOOR}`)-[:`{Rel.HAS_ZONE}`]->(z:`{Label.ZONE}`)-[:`{Rel.HAS_ROOM}`]->(:`{Label.GUEST_ROOM}`)
WHERE $floors IS NULL OR f.id IN $floors
RETURN DISTINCT z.id AS zone ORDER BY zone LIMIT 10000
"""


def hotel_config() -> FddConfig:
    """The thresholds the hotel is judged with: the defaults, with the weather-aware zone rules on."""
    return FddConfig(weather=WeatherThresholds(aware=True))


def run_hotel(
    db: relate.Connection, source: SeriesSource, config: FddConfig, *, tz: str, scenario: str | None = None
) -> tuple[RunResult, list[FaultRecord]]:
    """Every rule on by default, judged on the hotel, with a kWh estimate where a unit has its meter.

    A guest-room case whose repair stops cooling carries its fan coil's cooling in the flagged time
    instead (:func:`barid.fdd.estimate.with_fan_coil_cooling`): no meter sees a room.
    """
    result = run_rules(db, source, config, rules=rules_for())
    records = with_estimates(fault_records(result, config, scenario=scenario), source, tz)
    return result, with_fan_coil_cooling(db, records, result, source)


@dataclass(frozen=True, slots=True)
class Truth:
    """A planted fault as the twin's ground truth states it, resolved to the entities rules judge."""

    id: str
    kind: str
    title: str
    start: dt.date
    end: dt.date
    entities: frozenset[str]
    """What the fault's rule judges: its equipment, or the guest-room zones it affects."""
    touched: frozenset[str]
    """Also the equipment on the branches whose meters the fault moves (H1 loads the corridor MAU)."""
    impact_kwh_th: float | None

    def window(self, tz: str) -> tuple[pd.Timestamp, pd.Timestamp]:
        """Local midnight of the first day to local midnight after the last."""
        return local_stamp(self.start, tz), local_stamp(self.end + dt.timedelta(days=1), tz)

    def covers(self, unit: Unit, *, night: bool, touched: bool = False) -> bool:
        """A unit overlapping the fault on one of its entities (a night starts the day before at noon);
        with ``touched``, also on the equipment whose branch the fault loads."""
        first = self.start - dt.timedelta(days=1) if night else self.start
        on = unit[0] in self.entities or (touched and unit[0] in self.touched)
        return on and first <= unit[1] <= self.end


_METERED = f"""
MATCH (m:`{Label.METER}`) WHERE m.id IN $meters
OPTIONAL MATCH (m)-[:`{Rel.METERS}`]->(x)
RETURN m.branch AS branch, x.id AS target LIMIT 1000
"""


def _guest_zones(db: relate.Connection, floors: Sequence[str] | None) -> frozenset[str]:
    rows = db.execute(_GUEST_ZONES, {"floors": list(floors) if floors is not None else None}).fetchall()
    return frozenset(str(r["zone"]) for r in rows)


def _metered(db: relate.Connection, meters: Sequence[str]) -> frozenset[str]:
    rows = db.execute(_METERED, {"meters": list(meters)}).fetchall()
    return frozenset(str(v) for r in rows for v in (r["branch"], r["target"]) if v is not None)


def load_truth(path: Path, db: relate.Connection) -> list[Truth]:
    """The planted faults: floors resolve to their guest-room zones, equipment stays as named, and a
    fault naming neither (the PMS link) affects every guest room."""
    payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    truths: list[Truth] = []
    for item in payload["scenarios"]:
        entities: dict[str, list[str]] = item.get("entities") or {}
        if entities.get("equipment"):
            judged = frozenset(entities["equipment"])
        else:
            judged = _guest_zones(db, entities.get("floors"))
        impact = (item.get("impact") or {}).get("chw_kwh_th")
        truths.append(
            Truth(
                id=str(item["id"]),
                kind=str(item["kind"]),
                title=str(item["title"]),
                start=dt.date.fromisoformat(item["start"]),
                end=dt.date.fromisoformat(item["end"]),
                entities=judged,
                touched=_metered(db, entities.get("meters") or []) - judged,
                impact_kwh_th=float(impact) if impact is not None else None,
            )
        )
    return truths


def _is_room_rule(rule_id: str) -> bool:
    return rule_id.startswith("guest_room_")


def _dates(stamps: pd.DatetimeIndex, tz: str, night: bool) -> set[dt.date]:
    if not len(stamps):
        return set()
    local = stamps.tz_convert(tz) if stamps.tz is not None else stamps.tz_localize(tz)
    return set((local - NIGHT_SHIFT if night else local).date.tolist())


def _alarm_units(detection: Detection, tz: str) -> set[Unit]:
    """Each unit an alarm was active in, from the moment persistence was met to the episode's end."""
    night = _is_room_rule(detection.binding.rule.id)
    units: set[Unit] = set()
    for episode in detection.episodes:
        span = pd.date_range(episode.detected_at, episode.end, freq=detection.step)
        units.update((detection.binding.equipment_id, day) for day in _dates(span, tz, night))
    return units


def _judged_units(detection: Detection, tz: str) -> set[Unit]:
    if detection.judged is None:
        return set()
    night = _is_room_rule(detection.binding.rule.id)
    return {(detection.binding.equipment_id, d) for d in _dates(detection.judged, tz, night)}


def _first_alarm(detections: Iterable[Detection], truth: Truth, tz: str) -> pd.Timestamp | None:
    """The first alarm raised on one of the fault's entities while it was active."""
    start, end = truth.window(tz)
    stamps = [
        episode.detected_at
        for d in detections
        if d.binding.equipment_id in truth.entities
        for episode in d.episodes
        if start <= episode.detected_at < end
    ]
    return min(stamps) if stamps else None


def _estimated(records: Iterable[FaultRecord], rule: str, truth: Truth, tz: str) -> float | None:
    """The kWh the findings of the fault's rule on its entities estimate, over cases that overlap it."""
    start, end = truth.window(tz)
    kwh = [
        r.estimate.kwh
        for r in records
        if r.rule.id == rule
        and r.equipment_id in truth.entities
        and r.estimate is not None
        and r.case.first_seen < end
        and r.case.last_seen >= start
    ]
    return round(sum(kwh), 1) if kwh else None


@dataclass(frozen=True, slots=True)
class FaultScore:
    truth: Truth
    rule: str
    bound: bool
    active: int
    """Units of the fault the rule could judge."""
    alarmed: int
    first_alarm: pd.Timestamp | None
    false_alarms: int
    judged_outside: int
    explained_elsewhere: int
    """False alarms on units that another planted fault covers, or loads through its meters."""
    estimated_kwh: float | None = None
    """The screening estimate of the findings on the fault (kWh_th), where the unit has a meter."""

    @property
    def found(self) -> bool:
        return self.alarmed > 0

    def hours_to_detect(self, tz: str) -> float | None:
        if self.first_alarm is None:
            return None
        elapsed = self.first_alarm - self.truth.window(tz)[0]
        return round(elapsed.total_seconds() / 3600.0, 1)

    @property
    def precision(self) -> float | None:
        total = self.alarmed + self.false_alarms
        return round(self.alarmed / total, 3) if total else None


@dataclass(frozen=True, slots=True)
class RuleAlarms:
    """A rule with no planted fault meant for it: every alarm it raised is a false alarm."""

    rule: str
    units: int
    judged: int
    entities: tuple[str, ...]
    explained_elsewhere: int


@dataclass(frozen=True, slots=True)
class HotelEvaluation:
    faults: tuple[FaultScore, ...]
    others: tuple[RuleAlarms, ...]
    tz: str
    config: FddConfig
    unbound: tuple[str, ...] = field(default_factory=tuple)


def evaluate_hotel(
    result: RunResult,
    truths: Sequence[Truth],
    config: FddConfig,
    *,
    tz: str,
    records: Sequence[FaultRecord] = (),
) -> HotelEvaluation:
    """Score each planted fault's rule, and count the alarms of every other rule as false.

    ``records`` (the findings with their estimates) set each fault's estimated kWh beside the
    impact the twin simulated."""
    alarms: dict[str, set[Unit]] = {}
    judged: dict[str, set[Unit]] = {}
    by_rule: dict[str, list[Detection]] = {}
    for detection in result.detections:
        rule = detection.binding.rule.id
        by_rule.setdefault(rule, []).append(detection)
        alarms.setdefault(rule, set()).update(_alarm_units(detection, tz))
        judged.setdefault(rule, set()).update(_judged_units(detection, tz))

    def elsewhere(units: Iterable[Unit], rule: str, own: Truth | None) -> int:
        night = _is_room_rule(rule)
        others = [t for t in truths if t is not own]
        return sum(1 for u in units if any(t.covers(u, night=night, touched=True) for t in others))

    scores: list[FaultScore] = []
    for truth in truths:
        rule = TARGET_RULE[truth.kind]
        night = _is_room_rule(rule)
        fired, seen = alarms.get(rule, set()), judged.get(rule, set())
        active = {u for u in seen if truth.covers(u, night=night)}
        outside = fired - active
        scores.append(
            FaultScore(
                truth=truth,
                rule=rule,
                bound=rule in judged,
                active=len(active),
                alarmed=len(fired & active),
                first_alarm=_first_alarm(by_rule.get(rule, []), truth, tz),
                false_alarms=len(outside),
                judged_outside=len(seen - active),
                explained_elsewhere=elsewhere(outside, rule, truth),
                estimated_kwh=_estimated(records, rule, truth, tz),
            )
        )
    targets = set(TARGET_RULE.values())
    others = tuple(
        RuleAlarms(
            rule=rule,
            units=len(fired),
            judged=len(judged.get(rule, set())),
            entities=tuple(sorted({u[0] for u in fired})),
            explained_elsewhere=elsewhere(fired, rule, None),
        )
        for rule, fired in sorted(alarms.items())
        if rule not in targets and fired
    )
    return HotelEvaluation(tuple(scores), others, tz, config, result.unbound)


def _rate(false: int, judged: int) -> float | None:
    return round(1000.0 * false / judged, 2) if judged else None


def summarise_hotel(evaluation: HotelEvaluation, *, store: str, ground_truth: str) -> dict[str, Any]:
    """The JSON payload of ``reports/fdd/hotel_scenarios.json``."""
    tz = evaluation.tz
    faults = [
        {
            "id": s.truth.id,
            "kind": s.truth.kind,
            "title": s.truth.title,
            "window": [s.truth.start.isoformat(), s.truth.end.isoformat()],
            "rule": s.rule,
            "unit": "room-night" if _is_room_rule(s.rule) else "equipment-day",
            "thresholds_from": THRESHOLDS_FROM.get(s.rule, "fixed"),
            "bound": s.bound,
            "found": s.found,
            "active_units": s.active,
            "alarmed_units": s.alarmed,
            "recall": round(s.alarmed / s.active, 3) if s.active else None,
            "first_alarm": s.first_alarm.isoformat() if s.first_alarm is not None else None,
            "hours_to_detect": s.hours_to_detect(tz),
            "false_alarms": s.false_alarms,
            "false_alarms_explained_by_another_fault": s.explained_elsewhere,
            "judged_units_outside": s.judged_outside,
            "false_alarms_per_1000_units": _rate(s.false_alarms, s.judged_outside),
            "precision": s.precision,
            "simulated_impact_kwh_th": s.truth.impact_kwh_th,
            "estimated_kwh_th": s.estimated_kwh,
        }
        for s in evaluation.faults
    ]
    return {
        "simulated": True,
        "store": store,
        "ground_truth": ground_truth,
        "generated_by": "barid fdd hotel",
        "found": sum(1 for f in faults if f["found"]),
        "planted": len(faults),
        "units": {
            "room-night": "one guest room from noon, the hotel's check-out time, to the next noon",
            "equipment-day": "one AHU, MAU or ETS on one local day; each has its own chilled-water meter",
        },
        "faults": faults,
        "other_rules": [
            {
                "rule": o.rule,
                "alarmed_units": o.units,
                "judged_units": o.judged,
                "entities": list(o.entities),
                "inside_a_planted_fault": o.explained_elsewhere,
            }
            for o in evaluation.others
        ],
        "unbound": list(evaluation.unbound),
        "thresholds": evaluation.config.model_dump(mode="json"),
    }
