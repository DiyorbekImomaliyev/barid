"""Score the rules against the faults planted in the simulated Doha campus twin.

The twin's scenario file lists every planted fault with the entities it affects and its
inclusive date window: that is the ground truth. The rules never see it. They bind through
the campus graph and judge the simulated streams exactly as they would a real building's,
and only afterwards are the days each rule alarmed compared with the days each fault was
active.

The unit of scoring is an entity-day: one piece of equipment or one zone on one local day.
A planted fault is *active* on the operating days (the serving fan ran for at least an hour)
inside its window, narrowed by the fault's own definition where it has one: the weekend
fault only on its weekend days, the Ramadan fault only on Ramadan working days. Every alarm
of a rule meant for a fault that falls outside the fault's active entity-days is a false
alarm, wherever it is.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import pandas as pd
import relate

from barid.fdd.binding import stream_units
from barid.fdd.config import FddConfig
from barid.fdd.context import to_timestamp
from barid.fdd.engine import RunResult, evaluate_bindings, fault_records, run_rules
from barid.fdd.evaluate import operating_days
from barid.fdd.roles import unbound_reasons
from barid.fdd.rules import SCHEDULES
from barid.fdd.series import SeriesSource, to_si
from barid.schema import Label
from barid.schema.vocabulary import Rel
from barid.twin.scenario import Scenario

__all__ = [
    "EXPECTED_RULES",
    "CampusEvaluation",
    "FaultScore",
    "RuleScore",
    "alarm_units",
    "evaluate_campus",
    "summarise_campus",
]

EXPECTED_RULES: Mapping[str, tuple[str, ...]] = {
    "overcooling_unscheduled_rooms": ("zone_overcooled_unscheduled", "zone_too_cold"),
    "ahu_cooling_capacity_fault": ("ahu_sat_high_cooling_saturated",),
    "ahu_after_hours_operation": ("ahu_cooling_on_weekend", "ahu_fan_on_unoccupied"),
    "low_delta_t": ("ets_low_delta_t",),
    "ramadan_schedule_not_updated": ("ahu_cooling_ramadan_offhours",),
}
"""Which rules are meant to find each kind of planted fault, by the diagnosis each rule names."""

CAPACITY_EVIDENCE = (2.0, 0.95)
"""The twin's stated evidence of a fouled coil: supply air more than 2 K above its setpoint with
the chilled-water valve above 95 % (``doha_campus.yaml``, scenario S2). It is the twin's own
yardstick for when the fault shows, used to tell an undetectable day from a missed one."""

_FAN_CLASSES = ["Fan_On_Off_Status", "Fan_Status", "On_Off_Status", "Run_Status"]

_FANS = f"""
UNWIND $ids AS id
MATCH (e) WHERE e.id = id AND (e:`{Label.AHU}` OR e:`{Label.ZONE}` OR e:`{Label.ETS}`)
RETURN id, COLLECT {{
  MATCH (p:`{Label.POINT}`)-[:`{Rel.POINT_OF}`]->(e)
  WHERE p.brick_class IN $fan AND coalesce(p.part_class, '') IN ['', 'Supply_Fan']
  RETURN p.stream_id
}} + COLLECT {{
  MATCH (a:`{Label.AHU}`)-[:`{Rel.FEEDS}`]->()-[:`{Rel.SERVES}`]->(e)
  MATCH (p:`{Label.POINT}`)-[:`{Rel.POINT_OF}`]->(a)
  WHERE p.brick_class IN $fan AND coalesce(p.part_class, '') IN ['', 'Supply_Fan']
  RETURN p.stream_id
}} + COLLECT {{
  MATCH (e)-[:`{Rel.CHW_SUPPLIES}`]->(a:`{Label.AHU}`)
  MATCH (p:`{Label.POINT}`)-[:`{Rel.POINT_OF}`]->(a)
  WHERE p.brick_class IN $fan AND coalesce(p.part_class, '') IN ['', 'Supply_Fan']
  RETURN p.stream_id
}} AS fans
LIMIT 1000
"""

_CALENDAR = f"""
MATCH (b:`{Label.BUILDING}` {{id: $building}})-[:`{Rel.LOCATED_AT}`]->(s:`{Label.SITE}`)
RETURN coalesce(b.weekend_dows, s.weekend_dows) AS weekend, COLLECT {{
  MATCH (e:`{Label.EVENT}` {{kind: 'ramadan'}})-[:`{Rel.AFFECTS}`]->(s)
  RETURN [e.start, e.end]
}} AS ramadan
LIMIT 1
"""

Unit = tuple[str, dt.date]
"""An entity-day: an equipment or zone id and a local date."""


def _date(stamp: object, tz: str) -> dt.date:
    """The local date of a timestamp or of a datetime read from the graph."""
    return dt.date.fromisoformat(to_timestamp(stamp, tz).strftime("%Y-%m-%d"))


def alarm_units(result: RunResult, tz: str) -> dict[str, set[Unit]]:
    """Per rule, every entity-day on which one of its episodes was active after the alarm."""
    units: dict[str, set[Unit]] = {}
    for detection in result.detections:
        found = units.setdefault(detection.binding.rule.id, set())
        for episode in detection.episodes:
            first = episode.detected_at.tz_convert(tz).date()
            last = episode.end.tz_convert(tz).date()
            found.update((detection.binding.equipment_id, d.date()) for d in pd.date_range(first, last))
    return units


@dataclass(frozen=True, slots=True)
class RuleScore:
    """One rule (or all of a fault's rules together) against one planted fault."""

    rule: str
    bound: bool
    tp: int
    fp: int
    fn: int
    first_alarm: dt.date | None

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None


@dataclass(frozen=True, slots=True)
class FaultScore:
    """How the rules meant for one planted fault did on it."""

    scenario: Scenario
    observed: tuple[str, ...]
    """Entities of the fault that at least one of its rules bound to."""
    unobserved: tuple[str, ...]
    """Equipment and zones of the fault no rule for it could bind to (no points, or the wrong kind)."""
    active: frozenset[Unit]
    rules: tuple[RuleScore, ...]
    combined: RuleScore
    missed: tuple[dt.date, ...]
    """Active days on which none of the fault's rules alarmed."""
    evidence: frozenset[Unit] | None = None
    """Active entity-days on which the twin's own evidence criterion holds, where it states one."""
    evidence_alarmed: int = 0
    """How many of those entity-days the fault's rules alarmed on."""
    open_cases: tuple[tuple[str, str, dt.datetime], ...] = ()
    """Cases of the fault's rules on its entities still open when the data ends (rule, entity, since)."""


@dataclass(frozen=True, slots=True)
class CampusEvaluation:
    config: FddConfig
    result: RunResult
    faults: tuple[FaultScore, ...]
    alarms: Mapping[str, set[Unit]]
    unexplained: Mapping[str, set[Unit]]
    """Per rule, alarms on no entity-day of any planted fault the rule is meant for."""
    tz: str
    covered: Mapping[str, frozenset[Unit]]
    """Per rule, the active entity-days of every planted fault the rule is meant for."""
    scheduled: Mapping[str, tuple[str, ...]]
    """Per schedule-reading rule, the units it judged by their operating schedule."""
    fallback: Mapping[str, set[Unit]]
    """The same rules' alarms with every schedule withheld: the fixed-calendar behaviour."""
    unbound: Mapping[str, str]
    """Why each AHU rule that bound nothing cannot run here."""


def _active_units(
    db: relate.Connection,
    source: SeriesSource,
    scenario: Scenario,
    entities: Sequence[str],
    tz: str,
) -> frozenset[Unit]:
    calendar = db.execute(_CALENDAR, {"building": scenario.building}).single()
    weekend = {int(d) for d in (calendar["weekend"] or [])} if calendar else set()
    ramadan = [(_date(s, tz), _date(e, tz)) for s, e in calendar["ramadan"]] if calendar else []
    rows = db.execute(_FANS, {"ids": list(entities), "fan": _FAN_CLASSES}).fetchall()
    units: set[Unit] = set()
    for row in rows:
        fans = sorted({str(s) for s in row["fans"]})
        if not fans:
            continue
        running = source.load(fans).max(axis=1)
        for day in operating_days(running).index:
            date = _date(day, tz)
            if not scenario.active(date):
                continue
            if scenario.kind == "ahu_after_hours_operation" and date.isoweekday() not in set(
                scenario.integers("days")
            ):
                continue
            if scenario.kind == "ramadan_schedule_not_updated" and (
                date.isoweekday() in weekend or not any(s <= date < e for s, e in ramadan)
            ):
                continue
            units.add((str(row["id"]), date))
    return frozenset(units)


def _score(
    rule: str, bound: bool, alarms: set[Unit], active: frozenset[Unit], false_alarms: set[Unit]
) -> RuleScore:
    hits = alarms & active
    return RuleScore(
        rule=rule,
        bound=bound,
        tp=len(hits),
        fp=len(false_alarms),
        fn=len(active - alarms),
        first_alarm=min((d for _, d in hits), default=None),
    )


def _capacity_evidence(
    db: relate.Connection, source: SeriesSource, result: RunResult, active: frozenset[Unit], tz: str
) -> frozenset[Unit]:
    """Active entity-days on which, for at least one sample, the twin's fouled-coil evidence holds."""
    rise, opening = CAPACITY_EVIDENCE
    bindings = [
        d.binding
        for d in result.detections
        if d.binding.rule.id == "ahu_sat_high_cooling_saturated"
        and d.binding.equipment_id in {e for e, _ in active}
    ]
    units: set[Unit] = set()
    for binding in bindings:
        streams = [binding.roles[r] for r in ("fan", "sat", "sat_sp", "ccv_cmd")]
        frame = to_si(source.load(streams), stream_units(db, streams))
        fan, sat, sat_sp, valve = (frame[s] for s in streams)
        shows = (fan > 0.5) & (sat - sat_sp > rise) & (valve > opening)
        days = {_date(stamp, tz) for stamp in shows.index[shows.to_numpy()]}
        units |= {(binding.equipment_id, d) for d in days}
    return frozenset(units & active)


def _without_schedules(
    db: relate.Connection, source: SeriesSource, result: RunResult, config: FddConfig
) -> tuple[dict[str, tuple[str, ...]], RunResult]:
    """Re-judge every binding that carried a schedule as if the unit had none.

    The rules fall back to the fixed calendar (weekend, closures, Ramadan event hours) when the
    schedules param is absent, which is what the comparison measures.
    """
    scheduled = [d.binding for d in result.detections if d.binding.params.get(SCHEDULES)]
    units: dict[str, list[str]] = {}
    for binding in scheduled:
        units.setdefault(binding.rule.id, []).append(binding.equipment_id)
    withheld = [replace(b, params={k: v for k, v in b.params.items() if k != SCHEDULES}) for b in scheduled]
    return {r: tuple(sorted(u)) for r, u in units.items()}, evaluate_bindings(db, source, withheld, config)


def evaluate_campus(
    db: relate.Connection,
    source: SeriesSource,
    scenarios: Sequence[Scenario],
    *,
    tz: str,
    config: FddConfig | None = None,
) -> CampusEvaluation:
    """Run every rule on the campus graph and score the alarms against the planted ``scenarios``."""
    config = config or FddConfig()
    result = run_rules(db, source, config)
    alarms = alarm_units(result, tz)
    bound: dict[str, set[str]] = {}
    for detection in result.detections:
        bound.setdefault(detection.binding.rule.id, set()).add(detection.binding.equipment_id)

    planted: list[tuple[Scenario, tuple[str, ...], list[str], frozenset[Unit]]] = []
    for scenario in scenarios:
        expected = EXPECTED_RULES.get(scenario.kind, ())
        candidates = [*scenario.entities.get("equipment", ()), *scenario.entities.get("zones", ())]
        reachable = set().union(*(bound.get(rule, set()) for rule in expected)) if expected else set()
        observed = [e for e in candidates if e in reachable]
        active = _active_units(db, source, scenario, observed, tz)
        planted.append((scenario, expected, observed, active))

    covered: dict[str, set[Unit]] = {}
    for _, expected, _, active in planted:
        for rule in expected:
            covered.setdefault(rule, set()).update(active)
    unexplained = {rule: found - covered.get(rule, set()) for rule, found in alarms.items()}
    scheduled, withheld = _without_schedules(db, source, result, config)
    still_open = [r for r in fault_records(result, config) if r.status == "open"]
    fallback = alarm_units(withheld, tz)

    faults: list[FaultScore] = []
    for scenario, expected, observed, active in planted:
        scores = [
            _score(rule, rule in bound, alarms.get(rule, set()), active, unexplained.get(rule, set()))
            for rule in expected
        ]
        any_alarm = set().union(*(alarms.get(rule, set()) for rule in expected)) if expected else set()
        any_false = set().union(*(unexplained.get(rule, set()) for rule in expected)) if expected else set()
        candidates = [*scenario.entities.get("equipment", ()), *scenario.entities.get("zones", ())]
        evidence = (
            _capacity_evidence(db, source, result, active, tz)
            if scenario.kind == "ahu_cooling_capacity_fault"
            else None
        )
        faults.append(
            FaultScore(
                scenario=scenario,
                observed=tuple(observed),
                unobserved=tuple(e for e in candidates if e not in observed),
                active=active,
                rules=tuple(scores),
                combined=_score("any", any(s.bound for s in scores), any_alarm, active, any_false),
                missed=tuple(sorted({d for _, d in active - any_alarm})),
                evidence=evidence,
                evidence_alarmed=len(evidence & any_alarm) if evidence is not None else 0,
                open_cases=tuple(
                    (r.rule.id, r.equipment_id, r.case.first_seen.tz_convert(tz).to_pydatetime())
                    for r in still_open
                    if r.rule.id in expected and r.equipment_id in observed
                ),
            )
        )
    return CampusEvaluation(
        config,
        result,
        tuple(faults),
        alarms,
        unexplained,
        tz,
        covered={rule: frozenset(units) for rule, units in covered.items()},
        scheduled=scheduled,
        fallback={rule: fallback.get(rule, set()) for rule in scheduled},
        unbound=unbound_reasons(db, result.unbound),
    )


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _rule_summary(score: RuleScore, start: dt.date) -> dict[str, Any]:
    return {
        "rule": score.rule,
        "bound": score.bound,
        "tp": score.tp,
        "fp": score.fp,
        "fn": score.fn,
        "precision": _round(score.precision),
        "recall": _round(score.recall),
        "first_alarm": score.first_alarm.isoformat() if score.first_alarm else None,
        "days_to_first_alarm": (score.first_alarm - start).days if score.first_alarm else None,
    }


_SEASONS = ("DJF", "MAM", "JJA", "SON")
_SEASON = {month: _SEASONS[(month % 12) // 3] for month in range(1, 13)}
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _evidence_summary(fault: FaultScore) -> dict[str, Any] | None:
    if fault.evidence is None:
        return None
    weekdays = Counter(_WEEKDAYS[d.weekday()] for _, d in fault.evidence)
    return {
        "criterion": f"supply air more than {CAPACITY_EVIDENCE[0]:g} K above setpoint with the valve "
        f"above {CAPACITY_EVIDENCE[1] * 100:g} % for at least one sample",
        "entity_days": len(fault.evidence),
        "alarmed": fault.evidence_alarmed,
        "by_weekday": {w: weekdays[w] for w in _WEEKDAYS if weekdays[w]},
    }


def _false_alarm_groups(unexplained: Mapping[str, set[Unit]]) -> list[dict[str, Any]]:
    """False alarms grouped by rule and entity, with when they fall (season and weekday)."""
    groups: list[dict[str, Any]] = []
    for rule in sorted(unexplained):
        by_entity: dict[str, list[dt.date]] = {}
        for entity, day in unexplained[rule]:
            by_entity.setdefault(entity, []).append(day)
        for entity in sorted(by_entity):
            days = sorted(by_entity[entity])
            seasons = Counter(_SEASON[d.month] for d in days)
            weekdays = Counter(_WEEKDAYS[d.weekday()] for d in days)
            groups.append(
                {
                    "rule": rule,
                    "entity": entity,
                    "days": len(days),
                    "first": days[0].isoformat(),
                    "last": days[-1].isoformat(),
                    "by_season": {s: seasons[s] for s in _SEASONS if seasons[s]},
                    "by_weekday": {w: weekdays[w] for w in _WEEKDAYS if weekdays[w]},
                }
            )
    return groups


def _days_summary(units: set[Unit]) -> dict[str, Any]:
    weekdays = Counter(_WEEKDAYS[d.weekday()] for _, d in units)
    return {
        "entity_days": len(units),
        "entities": sorted({e for e, _ in units}),
        "by_weekday": {w: weekdays[w] for w in _WEEKDAYS if weekdays[w]},
    }


def _counts(alarms: set[Unit], covered: frozenset[Unit]) -> dict[str, int]:
    return {"tp": len(alarms & covered), "fp": len(alarms - covered), "fn": len(covered - alarms)}


def _schedule_summary(evaluation: CampusEvaluation) -> list[dict[str, Any]]:
    """Per schedule-reading rule: its entity-day counts with the graph's schedules and without them."""
    out: list[dict[str, Any]] = []
    for rule, units in sorted(evaluation.scheduled.items()):
        covered = evaluation.covered.get(rule, frozenset())
        now, before = evaluation.alarms.get(rule, set()), evaluation.fallback[rule]
        faults = [f.scenario.id for f in evaluation.faults if rule in EXPECTED_RULES.get(f.scenario.kind, ())]
        out.append(
            {
                "rule": rule,
                "faults": faults,
                "units_with_schedule": list(units),
                "without_schedules": _counts(before, covered),
                "with_schedules": _counts(now, covered),
                "false_alarms_removed": _days_summary((before - now) - covered),
                "false_alarms_added": _days_summary((now - before) - covered),
                "newly_missed": sorted(d.isoformat() for _, d in (before - now) & covered),
                "newly_found": sorted(d.isoformat() for _, d in (now - before) & covered),
            }
        )
    return out


def summarise_campus(evaluation: CampusEvaluation, *, store: str, scenario_file: str) -> dict[str, Any]:
    """Everything the campus report shows, as plain JSON (deterministic: no run timestamp)."""
    result = evaluation.result
    faults: list[dict[str, Any]] = []
    for fault in evaluation.faults:
        s = fault.scenario
        faults.append(
            {
                "id": s.id,
                "kind": s.kind,
                "title": s.title,
                "building": s.building,
                "start": s.start.isoformat(),
                "end": s.end.isoformat(),
                "evidence": s.evidence,
                "observed": list(fault.observed),
                "unobserved": list(fault.unobserved),
                "active_entity_days": len(fault.active),
                "rules": [_rule_summary(r, s.start) for r in fault.rules],
                "combined": _rule_summary(fault.combined, s.start),
                "missed_days": [d.isoformat() for d in fault.missed],
                "evidence_check": _evidence_summary(fault),
                "open_at_end": [
                    {"rule": rule, "equipment": entity, "since": since.isoformat()}
                    for rule, entity, since in fault.open_cases
                ],
            }
        )
    per_rule = {
        rule: {"alarm_entity_days": len(found), "false_alarm_entity_days": len(evaluation.unexplained[rule])}
        for rule, found in sorted(evaluation.alarms.items())
    }
    return {
        "dataset": {
            "store": store,
            "scenario_file": scenario_file,
            "simulated": True,
            "period": [
                result.start.isoformat() if result.start is not None else None,
                result.end.isoformat() if result.end is not None else None,
            ],
            "timezone": evaluation.tz,
        },
        "protocol": {
            "unit": "entity-day: one AHU, ETS or zone on one local day",
            "active": "operating days (serving fan on for at least 60 min) inside the fault's inclusive "
            "window; the weekend fault only on its listed weekdays, the Ramadan fault only on Ramadan "
            "working days of its building",
            "alarm": "an episode active from its alarm time to its end, counted on every local day it spans",
            "expected_rules": {kind: list(rules) for kind, rules in EXPECTED_RULES.items()},
            "false_alarm": "an alarm of a rule on an entity-day that is not active for any planted fault "
            "the rule is meant for",
        },
        "config": evaluation.config.model_dump(mode="json"),
        "faults": faults,
        "rules": per_rule,
        "false_alarms": _false_alarm_groups(evaluation.unexplained),
        "operating_schedules": _schedule_summary(evaluation),
        "unbound_rules": list(result.unbound),
        "unbound_reasons": dict(evaluation.unbound),
        "no_data": [
            {"rule": b.rule.id, "equipment": b.equipment_id, "reason": reason} for b, reason in result.no_data
        ],
    }
