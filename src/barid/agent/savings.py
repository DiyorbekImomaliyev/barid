"""Deterministic saving estimates for the measures the agent may recommend (ADR-005).

The model never does arithmetic on savings. It asks this module for an estimate by fault id
and quotes the estimate's id; the harness then copies the numbers into the Diagnosis. Each
estimate is labelled ``estimate``, states its method, inputs and assumptions, and carries the
site's ``simulated`` flag. An estimate is a screening number for ranking work; only M&V
(Guideline 14, :mod:`barid.mv`) turns a saving into a measured one.

Measures, by the rule that found the fault:

``zone_standby`` (zone_overcooled_unscheduled, zone_too_cold)
    An unscheduled teaching zone held in occupied mode. Saving per year = the building's
    chilled-water use over the 365 days ending on the fault's last day x the zone's
    unscheduled teaching area / the building's net area x the fraction standby removes.
    The fraction (0.7, range 0.5-0.9) is a Barid screening assumption, not a published
    coefficient: it says standby avoids most, not all, of that area's share, because the
    zone still receives some cooling at its standby setpoint and through its neighbours.
    When several episodes of one zone are cited, the longest sets the window, so a short
    recent episode cannot move the year onto data after a fix.

``weekend_schedule`` (ahu_cooling_on_weekend)
    Cooling on days the unit should be off: the day types its operating schedule keeps no
    hours for, as the rule judges them, or the weekend and campus closures for a unit with
    no schedule. Each day is judged by the schedule version in force on it, so a work order
    that changed the unit's hours changes which days count from its date. Saving = for each
    such day inside the fault's window, its chilled-water use above the median of the same
    kind of day of the same season outside the window, summed and clamped at zero. The 25th
    and 75th percentile baselines give the range.

``ramadan_schedule`` (ahu_cooling_ramadan_offhours)
    The normal schedule kept in Ramadan. The same comparison, on Ramadan working days inside
    the window against Ramadan working days of other years.

Days outside the window stand in for the counterfactual. Weather differences between them
are not modelled, which is one reason these are estimates.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import relate
from pydantic import BaseModel, ConfigDict

from barid.agent.digest import digest
from barid.catalog import Catalog
from barid.fdd.schedule import DAY_TYPES, ScheduleVersion, read_versions, version_in_force

__all__ = [
    "MEASURE_OF_RULE",
    "NOT_ESTIMABLE",
    "SCHEDULE_DAY_TYPES",
    "STANDBY_FRACTION",
    "EstimateError",
    "SavingEstimate",
    "estimate",
]

MEASURE_OF_RULE = {
    "zone_overcooled_unscheduled": "zone_standby",
    "zone_too_cold": "zone_standby",
    "ahu_cooling_on_weekend": "weekend_schedule",
    "ahu_cooling_ramadan_offhours": "ramadan_schedule",
}
NOT_ESTIMABLE = {
    "ets_low_delta_t": (
        "Low delta-T costs pumping energy and contracted capacity at the energy transfer station, "
        "not metered cooling energy; Barid has no deterministic estimator for it."
    ),
    "ahu_sat_high_cooling_saturated": (
        "A saturated coil is a capacity and comfort fault; repairing it can raise cooling use, "
        "so there is no saving to estimate."
    ),
}

STANDBY_FRACTION = 0.7
STANDBY_RANGE = (0.5, 0.9)
MIN_SEASON_DAYS = 5
"""Fewer comparison days than this in a season and the baseline pools every season."""

SCHEDULE_DAY_TYPES: dict[str, list[str]] = {
    "weekend_schedule": ["closed", "saturday"],
    "ramadan_schedule": ["ramadan"],
}
"""The schedule day types a schedule measure's estimate compares (``agent_saving_days``)."""


class EstimateError(ValueError):
    """The faults cannot be estimated together; the message tells the agent what to do."""


class SavingEstimate(BaseModel):
    """One deterministic saving estimate. ``kwh`` is None when the measure is not estimable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    estimate_id: str
    measure: str | None
    fault_ids: list[str]
    building: str | None
    kwh: float | None
    kwh_low: float | None
    kwh_high: float | None
    unit: str = "kWh_th"
    period: str
    method: str
    inputs: dict[str, Any]
    assumptions: list[str]
    label: Literal["estimate"] = "estimate"
    simulated: bool | None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class _Fault:
    id: str
    rule: str
    equipment: str


def estimate(db: relate.Connection, catalog: Catalog, fault_ids: Sequence[str]) -> SavingEstimate:
    """Estimate the saving of fixing ``fault_ids`` (one measure, one building) from graph facts."""
    ids = sorted(set(fault_ids))
    if not ids:
        msg = "pass at least one fault id"
        raise EstimateError(msg)
    faults = _lookup(db, catalog, ids)
    rules = {f.rule for f in faults}
    blocked = sorted(rules & set(NOT_ESTIMABLE))
    if blocked:
        if len(rules) > 1:
            msg = f"{blocked[0]} cannot be estimated; ask again without its faults"
            raise EstimateError(msg)
        return _not_estimable(ids, blocked[0])
    measures = {MEASURE_OF_RULE.get(rule) for rule in rules}
    if None in measures:
        unknown = sorted(r for r in rules if r not in MEASURE_OF_RULE)
        return _not_estimable(
            ids, unknown[0], reason=f"Barid has no deterministic estimator for {unknown[0]}."
        )
    if len(measures) > 1:
        names = ", ".join(sorted(str(m) for m in measures))
        msg = f"these faults need different measures ({names}); estimate each separately"
        raise EstimateError(msg)
    measure = str(measures.pop())
    if measure == "zone_standby":
        return _zone_standby(db, catalog, ids)
    return _schedule(db, catalog, ids, measure)


def _lookup(db: relate.Connection, catalog: Catalog, ids: list[str]) -> list[_Fault]:
    rows = db.execute(catalog.get("agent_fault_severity").statement, {"ids": ids}).fetchall()
    found = {str(r["fault"]): _Fault(str(r["fault"]), str(r["rule"]), str(r["equipment"])) for r in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        msg = f"unknown fault ids {missing}; take ids from agent_faults or fdd_fault_search"
        raise EstimateError(msg)
    return [found[i] for i in ids]


def _estimate_id(measure: str | None, ids: list[str]) -> str:
    return "EST-" + digest({"measure": measure, "faults": ids}).removeprefix("sha256:")[:10]


def _not_estimable(ids: list[str], rule: str, *, reason: str | None = None) -> SavingEstimate:
    return SavingEstimate(
        estimate_id=_estimate_id(None, ids),
        measure=None,
        fault_ids=ids,
        building=None,
        kwh=None,
        kwh_low=None,
        kwh_high=None,
        period="n/a",
        method="none",
        inputs={"rule": rule},
        assumptions=[],
        simulated=None,
        reason=reason or NOT_ESTIMABLE[rule],
    )


def _zone_standby(db: relate.Connection, catalog: Catalog, ids: list[str]) -> SavingEstimate:
    statement = catalog.get("agent_saving_zone_inputs").statement
    chosen: dict[str, dict[str, Any]] = {}
    for fault_id in ids:
        rows = db.execute(statement, {"fault": fault_id}).fetchall()
        if not rows:
            msg = f"{fault_id} is not on a zone with a metered building"
            raise EstimateError(msg)
        row = dict(rows[0])
        held = chosen.get(str(row["zone"]))
        if held is None or (float(row["hours"]), str(row["window_end"])) > (
            float(held["hours"]),
            str(held["window_end"]),
        ):
            chosen[str(row["zone"])] = row
    buildings = {str(r["building"]) for r in chosen.values()}
    if len(buildings) > 1:
        msg = f"these zones are in different buildings ({', '.join(sorted(buildings))}); estimate each alone"
        raise EstimateError(msg)
    zones: list[dict[str, Any]] = []
    share_kwh = 0.0
    for zone, row in sorted(chosen.items()):
        area = float(row["building_area_m2"] or 0.0)
        unscheduled = float(row["unscheduled_area_m2"] or 0.0)
        building_kwh = float(row["building_kwh"] or 0.0)
        share = building_kwh * unscheduled / area if area > 0 else 0.0
        share_kwh += share
        zones.append(
            {
                "zone": zone,
                "fault": row["fault"],
                "unscheduled_area_m2": unscheduled,
                "building_area_m2": area,
                "building_kwh": round(building_kwh),
                "window_end": row["window_end"],
                "days": int(row["days"]),
                "area_share_kwh": round(share),
            }
        )
    low, high = STANDBY_RANGE
    first = next(iter(chosen.values()))
    return SavingEstimate(
        estimate_id=_estimate_id("zone_standby", ids),
        measure="zone_standby",
        fault_ids=ids,
        building=buildings.pop(),
        kwh=round(share_kwh * STANDBY_FRACTION),
        kwh_low=round(share_kwh * low),
        kwh_high=round(share_kwh * high),
        period="per year (the 365 days ending on the last day of each zone's longest episode)",
        method="area share of building chilled-water use x standby fraction",
        inputs={"zones": zones, "standby_fraction": STANDBY_FRACTION, "standby_range": list(STANDBY_RANGE)},
        assumptions=[
            "Barid screening assumption, not a published coefficient: standby avoids 70 % "
            "(range 50-90 %) of the unscheduled teaching area's share of the building's cooling.",
            "Cooling is shared in proportion to net floor area.",
        ],
        simulated=bool(first["simulated"]),
    )


def _schedule(db: relate.Connection, catalog: Catalog, ids: list[str], measure: str) -> SavingEstimate:
    statement = catalog.get("agent_saving_days").statement
    rows: list[dict[str, Any]] = []
    for fault_id in ids:
        found = db.execute(
            statement, {"fault": fault_id, "day_types": SCHEDULE_DAY_TYPES[measure]}
        ).fetchall()
        if not found:
            msg = f"{fault_id} has no metered building to compare against"
            raise EstimateError(msg)
        rows.append(dict(found[0]))
    buildings = {str(r["building"]) for r in rows}
    if len(buildings) > 1:
        msg = f"these faults are in different buildings ({', '.join(sorted(buildings))}); estimate each alone"
        raise EstimateError(msg)
    try:
        followed = {_versions_key(read_versions(r["schedules"])): read_versions(r["schedules"]) for r in rows}
    except ValueError as exc:
        raise EstimateError(str(exc)) from exc
    if len(followed) > 1:
        names = sorted(_schedule_text(v) or "none" for v in followed.values())
        msg = (
            f"these faults' units follow different operating schedules ({'; '.join(names)}); "
            "estimate each alone"
        )
        raise EstimateError(msg)
    versions = followed.popitem()[1]
    weekend = {int(d) for d in rows[0]["weekend_dows"] or []}
    days: dict[str, dict[str, Any]] = {}
    for row in rows:
        for day in row["days"]:
            held = days.setdefault(str(day["day"]), dict(day))
            held["inside"] = bool(held["inside"]) or bool(day["inside"])
    relevant = [d for d in days.values() if _counts(measure, d, weekend, _off_on(versions, d))]
    inside = [d for d in relevant if d["inside"]]
    outside = [d for d in relevant if not d["inside"]]
    if not inside or not outside:
        return _not_estimable(
            ids,
            rows[0]["rule"],
            reason="No comparable days inside and outside the fault window, so no baseline.",
        )
    totals = {"p25": 0.0, "p50": 0.0, "p75": 0.0}
    baselines: dict[str, dict[str, float]] = {}
    for day in inside:
        season = str(day["season"])
        if season not in baselines:
            pool = [float(d["kwh"]) for d in outside if d["season"] == season]
            if len(pool) < MIN_SEASON_DAYS:
                pool = [float(d["kwh"]) for d in outside]
            baselines[season] = {q: float(np.percentile(pool, int(q[1:]))) for q in totals} | {
                "days": float(len(pool))
            }
        for q in totals:
            totals[q] += max(0.0, float(day["kwh"]) - baselines[season][q])
    windows = sorted(tuple(r["window"]) for r in rows)
    kind = "closed days" if measure == "weekend_schedule" else "Ramadan working days"
    return SavingEstimate(
        estimate_id=_estimate_id(measure, ids),
        measure=measure,
        fault_ids=ids,
        building=buildings.pop(),
        kwh=round(totals["p50"]),
        kwh_low=round(totals["p75"]),
        kwh_high=round(totals["p25"]),
        period=f"the fault window{'s' if len(windows) > 1 else ''} "
        + ", ".join(f"{a} to {b}" for a, b in windows)
        + f" ({len(inside)} {kind})",
        method=f"excess over the seasonal median of {kind} outside the window",
        inputs={
            "meter": rows[0]["meter"],
            "schedule": _schedule_text(versions),
            "affected_days": len(inside),
            "comparison_days": len(outside),
            "inside_kwh": round(sum(float(d["kwh"]) for d in inside)),
            "baselines": {s: {k: round(v, 1) for k, v in b.items()} for s, b in sorted(baselines.items())},
        },
        assumptions=[
            f"{kind.capitalize()} outside the window show what the building uses when the schedule is right.",
            _closed_days(measure, versions),
            "Weather differences between the compared days are not modelled.",
            "Saving counts only the observed window; a recurring fault would cost more.",
        ],
        simulated=bool(rows[0]["simulated"]),
    )


def _versions_key(versions: Sequence[ScheduleVersion]) -> tuple[tuple[str, str, str], ...]:
    return tuple((v.schedule.id, str(v.start), str(v.until)) for v in versions)


def _off_types(version: ScheduleVersion) -> frozenset[str]:
    return frozenset(t for t in DAY_TYPES if not version.schedule.hours(t))


def _off_on(versions: Sequence[ScheduleVersion], day: dict[str, Any]) -> frozenset[str] | None:
    """The day types the schedule in force on ``day`` keeps no hours for; None when none is in force."""
    version = version_in_force(versions, dt.date.fromisoformat(str(day["day"])))
    return None if version is None else _off_types(version)


def _schedule_text(versions: Sequence[ScheduleVersion]) -> str | None:
    """The schedule an estimate judged days by: its id, or each version with its dates."""
    if not versions:
        return None
    [only, *more] = versions
    if not more and only.start is None and only.until is None:
        return only.schedule.id
    return "; ".join(v.label for v in reversed(versions))


def _counts(measure: str, day: dict[str, Any], weekend: set[int], off: frozenset[str] | None) -> bool:
    """Whether ``day`` is the kind of day the measure is about.

    A closed day is one the unit's operating schedule keeps no hours for, as the weekend rule
    judges it; a unit without a schedule falls back, as the rule does, to the weekend and the
    campus closures.
    """
    closed = int(day["dow"]) in weekend or day["day_type"] == "closed"
    if measure == "weekend_schedule":
        return closed if off is None else day["day_type"] in off
    return not closed


def _closed_days(measure: str, versions: Sequence[ScheduleVersion]) -> str:
    if measure != "weekend_schedule":
        return "Ramadan working days are Ramadan days that are not a weekend day or a closure."
    if not versions:
        return "The unit follows no operating schedule, so closed days are weekend days and campus closures."
    [only, *more] = versions
    if not more and only.start is None and only.until is None:
        return (
            f"Closed days are the day types schedule {only.schedule.id} keeps no hours for: "
            f"{', '.join(sorted(_off_types(only)))}."
        )
    each = "; ".join(f"{v.label}: {', '.join(sorted(_off_types(v)))}" for v in reversed(versions))
    return (
        "Closed days are, on each date, the day types the schedule in force then keeps no hours for "
        f"({each}); a date with none in force falls back to weekend days and campus closures."
    )
