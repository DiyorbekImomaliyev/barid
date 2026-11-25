"""The fault-detection rules: what each one needs, when it may judge, and what counts as a fault.

Each rule has three parts. Its Cypher binding query (``queries/rules/<id>.cypher``) finds,
per piece of equipment, the stream that plays each *role* the rule needs. Its condition,
here, is vectorised pandas over those streams. The writer turns the result into ``Fault``
nodes. Because a rule only ever sees roles, the same rule runs on any building whose graph
can bind them, and a building that lacks a point simply does not bind that rule.

Every condition returns the samples it could judge (``evaluable``), the samples that break
the rule (``condition``) and by how much (``excess``, in the rule's unit, zero at the
threshold). Persistence is applied afterwards, in :mod:`barid.fdd.episodes`.

Provenance per rule, in our own words, is in ``queries/rules/PROVENANCE.md``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import pandas as pd

from barid.fdd.config import FddConfig
from barid.fdd.context import local_index, minute_of_day, scheduled_mask, to_timestamp, window_mask
from barid.fdd.episodes import Episode, FaultCase
from barid.fdd.modes import COIL_OFF, MECHANICAL_COOLING, Mode, classify_modes, minutes_in_state, settled
from barid.fdd.schedule import (
    ScheduleVersion,
    SiteCalendar,
    clock,
    closed_days,
    day_types,
    hours_text,
    local_date,
    read_versions,
    scheduled_hours,
    site_calendar,
    version_in_force,
    version_index,
    versions_by_sample,
)
from barid.schema import Label

__all__ = ["REGISTRY", "Diagnosis", "RuleInput", "RuleSpec", "Verdict", "rules_for"]


class Diagnosis(StrEnum):
    """The fault class a rule points to. Used to score diagnoses, not only detections."""

    COOLING_CAPACITY = "cooling_capacity"
    COOLING_VALVE_LEAK = "cooling_valve_leak"
    COOLING_VALVE_STUCK = "cooling_valve_stuck"
    OA_DAMPER = "oa_damper"
    TEMPERATURE_SENSOR = "temperature_sensor"
    SCHEDULE = "schedule"
    OVERCOOLING = "overcooling"
    VAV_DAMPER = "vav_damper"
    LOW_DELTA_T = "low_delta_t"


@dataclass(frozen=True, slots=True)
class RuleInput:
    """Bound streams (columns named by role, SI units, regular index) and static context."""

    frame: pd.DataFrame
    params: Mapping[str, object]
    config: FddConfig
    step: pd.Timedelta

    def __getitem__(self, role: str) -> pd.Series:
        return pd.Series(self.frame[role], index=self.frame.index, dtype=float)

    def get(self, role: str) -> pd.Series | None:
        if role not in self.frame.columns:
            return None
        series = self[role]
        return series if bool(series.notna().to_numpy().any()) else None

    def number(self, key: str, default: float) -> float:
        value = self.params.get(key)
        return float(str(value)) if value is not None else default

    def items(self, key: str) -> list[Mapping[str, object]]:
        return _mappings(self.params, key)

    def text(self, key: str, default: str) -> str:
        value = self.params.get(key)
        return str(value) if value else default


@dataclass(frozen=True, slots=True)
class Verdict:
    evaluable: pd.Series
    condition: pd.Series
    excess: pd.Series


Condition = Callable[[RuleInput], Verdict]
Stamps = tuple[pd.Timestamp, pd.Timestamp]
Hours = tuple[int, int]
"""A daily window in local minutes after midnight."""
Explain = Callable[[Mapping[str, object], FddConfig, FaultCase], str]
"""Context for one fault case's note, from the binding's params (which schedule applied, and how)."""


def _mappings(params: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    value = params.get(key)
    if not isinstance(value, Sequence) or isinstance(value, str):
        return []
    return [item for item in value if isinstance(item, Mapping)]  # pyright: ignore[reportUnknownVariableType]


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """A rule's identity, its roles, and how its result reads to a person."""

    id: str
    code: str
    title: str
    equipment: Label
    diagnosis: Diagnosis
    source: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    unit: str
    scale: float
    """Excess (in ``unit``) that counts as fully severe."""
    symptom: str
    causes: tuple[str, ...]
    condition: Condition
    explain: Explain | None = None
    """Adds case-specific context to the fault note; rules without one need none."""

    @property
    def roles(self) -> tuple[str, ...]:
        return self.required + self.optional


def _verdict(evaluable: pd.Series, excess: pd.Series, *, also: pd.Series | None = None) -> Verdict:
    evaluable = evaluable.fillna(False).astype(bool) & excess.notna()
    condition = evaluable & (excess > 0)
    if also is not None:
        condition &= also.fillna(False).astype(bool)
    return Verdict(evaluable=evaluable, condition=condition, excess=excess.where(condition, 0.0))


@dataclass(frozen=True, slots=True)
class _AhuState:
    operating: pd.Series
    mode: pd.Series
    settled: pd.Series


def _operating(inp: RuleInput, fan_role: str = "fan", occ_role: str = "occ") -> pd.Series:
    """Fan running, and occupied when an occupancy status is bound."""
    fan_on = inp[fan_role] > 0.5
    occ = inp.get(occ_role)
    return fan_on & (occ > 0.5) if occ is not None else fan_on


def _ahu_state(inp: RuleInput) -> _AhuState:
    operating = _operating(inp)
    mode = classify_modes(
        operating,
        inp.get("ccv_cmd"),
        inp.get("oad_cmd"),
        oa_damper_min=inp.number("min_oa_damper", inp.config.ahu.min_oa_damper),
        heating_valve=inp.get("hcv_cmd"),
        apar=inp.config.apar,
    )
    return _AhuState(operating, mode, settled(operating, mode, inp.step, inp.config.apar))


def _in_modes(mode: pd.Series, modes: frozenset[Mode]) -> pd.Series:
    return mode.isin([int(m) for m in modes])


# --- AHU rules (NISTIR 7365 APAR) -------------------------------------------------------


def _sat_high_cooling_saturated(inp: RuleInput) -> Verdict:
    apar, state = inp.config.apar, _ahu_state(inp)
    evaluable = state.settled & _in_modes(state.mode, MECHANICAL_COOLING)
    saturated = (inp["ccv_cmd"] - 1.0).abs() <= apar.eps_cc
    return _verdict(evaluable, inp["sat"] - inp["sat_sp"] - apar.eps_t, also=saturated)


def _sat_below_mat_valve_closed(inp: RuleInput) -> Verdict:
    apar, state = inp.config.apar, _ahu_state(inp)
    evaluable = state.settled & _in_modes(state.mode, COIL_OFF)
    return _verdict(evaluable, inp["mat"] + apar.dt_supply_fan - apar.eps_t - inp["sat"])


def _sat_above_mat_coil_off(inp: RuleInput) -> Verdict:
    apar, state = inp.config.apar, _ahu_state(inp)
    evaluable = state.settled & (state.mode == Mode.FREE_COOLING)
    return _verdict(evaluable, inp["sat"] - inp["mat"] - apar.dt_supply_fan - apar.eps_t)


def _oa_fraction_off_minimum(inp: RuleInput) -> Verdict:
    apar, state = inp.config.apar, _ahu_state(inp)
    mat, rat, oat = inp["mat"], inp["rat"], inp["oat"]
    spread = rat - oat
    at_minimum = _in_modes(state.mode, frozenset({Mode.HEATING, Mode.MECH_COOLING_MIN_OA}))
    evaluable = state.settled & at_minimum & (spread.abs() >= apar.dt_min)
    oa_fraction = (mat - rat) / (oat - rat).where(spread.abs() >= apar.dt_min)
    design = inp.number("min_oa_fraction", inp.config.ahu.min_oa_fraction)
    return _verdict(evaluable, (oa_fraction - design).abs() - apar.eps_f)


def _mat_not_oat_full_economizer(inp: RuleInput) -> Verdict:
    apar, state = inp.config.apar, _ahu_state(inp)
    evaluable = state.settled & (state.mode == Mode.MECH_COOLING_FULL_OA)
    return _verdict(evaluable, (inp["oat"] - inp["mat"]).abs() - apar.eps_t)


def _mat_outside_oa_ra_range(inp: RuleInput) -> Verdict:
    apar, state = inp.config.apar, _ahu_state(inp)
    mat, rat, oat = inp["mat"], inp["rat"], inp["oat"]
    below = np.minimum(rat, oat) - apar.eps_t - mat
    above = mat - np.maximum(rat, oat) - apar.eps_t
    return _verdict(state.settled, pd.Series(np.maximum(below, above), index=mat.index))


def _fan_on_unoccupied(inp: RuleInput) -> Verdict:
    fan, occ = inp["fan"], inp["occ"]
    evaluable = fan.notna() & occ.notna()
    running_empty = ((fan > 0.5) & (occ <= 0.5)).astype(float)
    return _verdict(evaluable, running_empty.where(running_empty > 0, -1.0))


def _cooling_valve_not_closing(inp: RuleInput) -> Verdict:
    eps, cmd, pos = inp.config.zone.eps_feedback, inp["ccv_cmd"], inp["ccv_pos"]
    evaluable = _operating(inp) & (cmd <= inp.config.apar.eps_cc)
    return _verdict(evaluable, pos - cmd - eps)


def _cooling_valve_not_tracking(inp: RuleInput) -> Verdict:
    eps, cmd, pos = inp.config.zone.eps_feedback, inp["ccv_cmd"], inp["ccv_pos"]
    evaluable = _operating(inp) & (cmd > inp.config.apar.eps_cc)
    return _verdict(evaluable, (pos - cmd).abs() - eps)


def _oa_damper_feedback_mismatch(inp: RuleInput) -> Verdict:
    eps = inp.config.zone.eps_feedback
    return _verdict(_operating(inp), (inp["oad_pos"] - inp["oad_cmd"]).abs() - eps)


# --- Zone, terminal-unit and plant rules -------------------------------------------------


def _zone_too_cold(inp: RuleInput) -> Verdict:
    operating = _operating(inp)
    warm_up_done = minutes_in_state(operating, inp.step) >= inp.config.apar.occupancy_delay_min
    lower = inp.number("heating_setpoint_c", inp.number("setpoint_c", float("nan")))
    return _verdict(operating & warm_up_done, lower - inp.config.zone.eps_t - inp["zone_temp"])


def _vav_damper_feedback_mismatch(inp: RuleInput) -> Verdict:
    eps = inp.config.zone.eps_feedback
    return _verdict(_operating(inp), (inp["damper_pos"] - inp["damper_cmd"]).abs() - eps)


def _ets_low_delta_t(inp: RuleInput) -> Verdict:
    plant = inp.config.plant
    delta_t = inp["chwr_temp"] - inp["chws_temp"]
    flow = inp.get("chw_flow")
    loaded = (
        flow > plant.min_flow_fraction * float(flow.quantile(0.99)) if flow is not None else delta_t.notna()
    )
    design = inp.number("design_delta_t", plant.design_delta_t)
    return _verdict(loaded, design - plant.eps_delta_t - delta_t)


# --- Context rules: telemetry joined with the timetable and the calendar ------------------


def _cooling_effort(inp: RuleInput, running: pd.Series) -> pd.Series:
    """How hard the unit is cooling (valve command), or 1 while running when no valve is bound."""
    valve = inp.get("ccv_cmd")
    effort = valve.clip(lower=0.0) if valve is not None else running.astype(float)
    return effort.where(running & (effort > inp.config.apar.eps_cc), -1.0)


def _windows(inp: RuleInput, key: str, tz: str) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    return [(to_timestamp(w["start"], tz), to_timestamp(w["end"], tz)) for w in inp.items(key)]


def _timetabled(inp: RuleInput, index: pd.DatetimeIndex, tz: str) -> np.ndarray:
    terms = [
        (to_timestamp(t["start"], tz), to_timestamp(t["end"], tz), str(t.get("kind") or "regular"))
        for t in inp.items("terms")
    ]
    return scheduled_mask(
        index,
        inp.items("slots"),
        precool_min=inp.config.context.precool_min,
        ramadan=_windows(inp, "ramadan", tz),
        terms=terms,
    )


def _zone_overcooled_unscheduled(inp: RuleInput) -> Verdict:
    ctx = inp.config.context
    temp = inp["zone_temp"]
    tz = inp.text("tz", ctx.timezone)
    local = local_index(pd.DatetimeIndex(temp.index), tz)
    unscheduled = pd.Series(~_timetabled(inp, local, tz), index=temp.index)
    fan = inp.get("fan")
    conditioned = fan > 0.5 if fan is not None else temp.notna()
    floor = inp.number("setpoint_c", float("nan")) - ctx.overcool_band
    return _verdict(unscheduled & conditioned, floor - temp)


def _weekend_dows(params: Mapping[str, object], config: FddConfig) -> set[int]:
    configured = params.get("weekend_dows")
    if isinstance(configured, Sequence) and not isinstance(configured, str) and configured:
        return {int(str(d)) for d in configured}  # pyright: ignore[reportUnknownVariableType]
    return set(config.context.weekend_dows)


def _calendar(params: Mapping[str, object], tz: str) -> SiteCalendar:
    return site_calendar(
        closures=_mappings(params, "closures"),
        terms=_mappings(params, "terms"),
        ramadan=_mappings(params, "ramadan"),
        tz=tz,
    )


SCHEDULES = "schedules"
"""The binding param that carries a unit's ``FOLLOWS_SCHEDULE`` edges, each ``{from, until, schedule}``."""


def _weekday(local: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray(local.isocalendar().day, dtype=int)


def _cooling_on_weekend(inp: RuleInput) -> Verdict:
    """Judge the days the schedule in force keeps no hours for; with none, the weekend and closures."""
    tz = inp.text("tz", inp.config.context.timezone)
    running = inp["fan"] > 0.5
    local = local_index(pd.DatetimeIndex(running.index), tz)
    versions = read_versions(inp.params.get(SCHEDULES))
    which = versions_by_sample(local, versions)
    closed = np.zeros(len(local), dtype=bool)
    if versions:
        types = day_types(local, _calendar(inp.params, tz))
        for i, version in enumerate(versions):
            closed |= (which == i) & closed_days(types, version.schedule)
    unscheduled = which < 0
    if unscheduled.any():
        weekend = np.isin(_weekday(local), sorted(_weekend_dows(inp.params, inp.config)))
        closed |= unscheduled & (weekend | window_mask(local, _windows(inp, "closures", tz)))
    unused = pd.Series(closed & ~_timetabled(inp, local, tz), index=running.index)
    return _verdict(unused, _cooling_effort(inp, running))


def _ramadan_hours(params: Mapping[str, object], config: FddConfig, tz: str) -> list[tuple[Stamps, Hours]]:
    """Each Ramadan event's dates and working window: the event's own hours, else the configured ones."""
    ctx = config.context
    spans: list[tuple[Stamps, Hours]] = []
    for event in _mappings(params, "ramadan"):
        start, end = to_timestamp(event["start"], tz), to_timestamp(event["end"], tz)
        hours = (
            int(str(event.get("work_start_min") or ctx.ramadan_hours[0])),
            int(str(event.get("work_end_min") or ctx.ramadan_hours[1])),
        )
        spans.append(((start, end), hours))
    return spans


def _cooling_ramadan_offhours(inp: RuleInput) -> Verdict:
    """Judge Ramadan workdays outside the Ramadan hours of the schedule in force that day.

    Under a schedule, a Ramadan date is judged only when it resolves to the ``ramadan`` day
    type: a term Saturday in Ramadan keeps its Saturday hours, and a closed day is the weekend
    rule's. On a date with no schedule in force, the Ramadan event's working hours apply on
    every Ramadan day outside the weekend.
    """
    ctx = inp.config.context
    tz = inp.text("tz", ctx.timezone)
    running = inp["fan"] > 0.5
    local = local_index(pd.DatetimeIndex(running.index), tz)
    versions = read_versions(inp.params.get(SCHEDULES))
    which = versions_by_sample(local, versions)
    off_hours = np.zeros(len(local), dtype=bool)
    if versions:
        types = day_types(local, _calendar(inp.params, tz))
        for i, version in enumerate(versions):
            judged = (which == i) & (types == "ramadan")
            if judged.any():
                off_hours |= judged & ~scheduled_hours(
                    local, types, version.schedule, lead_min=ctx.precool_min
                )
    unscheduled = which < 0
    if unscheduled.any():
        minute = minute_of_day(local)
        weekend = np.isin(_weekday(local), sorted(_weekend_dows(inp.params, inp.config)))
        event_hours = np.zeros(len(local), dtype=bool)
        for (start, end), (open_min, close_min) in _ramadan_hours(inp.params, inp.config, tz):
            during = (local >= start) & (local < end)
            event_hours |= during & ((minute < open_min - ctx.precool_min) | (minute >= close_min))
        off_hours |= unscheduled & event_hours & ~weekend
    unused = pd.Series(off_hours & ~_timetabled(inp, local, tz), index=running.index)
    return _verdict(unused, _cooling_effort(inp, running))


# --- Fault-note context for the calendar rules --------------------------------------------

_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_CLOSED_KINDS = {
    "closed": "Fridays, holidays, campus closures and Saturdays out of term",
    "saturday": "term Saturdays",
    "ramadan": "Ramadan workdays",
    "term": "term days",
    "break": "break days",
}
_LISTED_DAYS = 5


def _hours(value: float) -> str:
    return f"{value:.1f}".removesuffix(".0")


def _listed(labels: Sequence[str]) -> str:
    more = len(labels) - _LISTED_DAYS
    return ", ".join(labels[:_LISTED_DAYS]) + (f", and {more} more" if more > 0 else "")


def _schedule_basis(version: ScheduleVersion) -> str:
    """Names the schedule and the version of it that judged the days, so a note can be audited."""
    name = version.schedule.name
    return f"Judged against its {name} operating schedule ({version.label}), read from the graph"


def _fallback(versions: Sequence[ScheduleVersion], fallback: str, days: Sequence[dt.date]) -> str:
    if not versions:
        return (
            f"No operating schedule is linked to this unit in the graph, so the fallback applied: {fallback}"
        )
    shown = _listed([d.isoformat() for d in days])
    return f"No operating schedule was in force on {shown}, so the fallback applied: {fallback}"


def _episode_day(episode: Episode, tz: str) -> dt.date:
    return local_date(to_timestamp(episode.start, tz))


def _case_days(case: FaultCase, tz: str) -> list[dt.date]:
    days = {_episode_day(e, tz) for e in case.episodes}
    return sorted(days | {local_date(to_timestamp(e.end, tz)) for e in case.episodes})


def _closed_reason(calendar: SiteCalendar, day: dt.date, kind: str) -> str:
    weekday = _DAY_NAMES[day.isoweekday() - 1]
    return calendar.closures.get(day) or {
        "saturday": "term Saturday",
        "closed": f"{weekday} out of term" if day.isoweekday() == 6 else weekday,
    }.get(kind, f"{weekday}, {kind}")


def _explain_weekend(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    """One sentence pair per schedule version the case's days fall under, in date order."""
    tz = str(params.get("tz") or config.context.timezone)
    versions = read_versions(params.get(SCHEDULES))
    calendar = _calendar(params, tz)
    groups: dict[int, list[dt.date]] = {}
    for day in _case_days(case, tz):
        groups.setdefault(version_index(versions, day), []).append(day)
    parts: list[str] = []
    for index, days in sorted(groups.items(), key=lambda g: g[1][0]):
        if index < 0:
            names = ", ".join(_DAY_NAMES[d - 1] for d in sorted(_weekend_dows(params, config)))
            fallback = f"the site weekend ({names}) and the holiday and closure calendar"
            parts.append(_fallback(versions, fallback, days) + ".")
            continue
        schedule = versions[index].schedule
        labels: list[str] = []
        for day in days:
            kind = calendar.day_type(day)
            if not schedule.hours(kind):
                labels.append(f"{day.isoformat()} ({_closed_reason(calendar, day, kind)})")
        if not labels:
            continue
        kinds = [_CLOSED_KINDS[t] for t in _CLOSED_KINDS if not schedule.hours(t)]
        parts.append(
            f"{_schedule_basis(versions[index])}: it keeps no hours on {' or '.join(kinds)}. "
            f"The unit cooled on {len(labels)} such day(s): {_listed(labels)}."
        )
    return " ".join(parts)


def _offset(episode: Episode, windows: Sequence[Hours], tz: str) -> tuple[str, int, float] | None:
    """Which window boundary an off-hours run sits against, and by how many hours it overran it.

    A run that starts after a window closes ran ``past`` its end (until the run stopped); one
    that starts before a window opens started ``before`` it.
    """
    start = to_timestamp(episode.start, tz)
    begun = start.hour * 60 + start.minute
    stopped = begun + episode.minutes
    ends = [end for _, end in windows if end <= begun]
    if ends:
        return "past", max(ends), (stopped - max(ends)) / 60.0
    opens = [opening for opening, _ in windows if opening >= begun]
    if opens:
        return "before", min(opens), (min(opens) - begun) / 60.0
    return None


def _overruns(
    episodes: Sequence[Episode], tz: str, hours_on: Callable[[dt.date], Sequence[Hours]], what: str
) -> str:
    groups: dict[tuple[str, int], list[tuple[dt.date, float]]] = {}
    for episode in episodes:
        day = _episode_day(episode, tz)
        found = _offset(episode, hours_on(day), tz)
        if found is not None:
            groups.setdefault(found[:2], []).append((day, found[2]))
    phrases: list[str] = []
    for (side, boundary), runs in sorted(groups.items(), key=lambda g: (g[0][0] != "past", g[0][1])):
        hours = [h for _, h in runs]
        edge = "end" if side == "past" else "start"
        verb = "running" if side == "past" else "starting"
        days = len({d for d, _ in runs})
        phrases.append(
            f"{verb} {_hours(float(np.median(hours)))} h {side} its {what} {edge} of {clock(boundary)} "
            f"on {days} day(s) (at most {_hours(max(hours))} h)"
        )
    return " and ".join(phrases)


def _explain_ramadan(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    """One account per schedule version the case's runs fall under, in date order."""
    tz = str(params.get("tz") or config.context.timezone)
    versions = read_versions(params.get(SCHEDULES))
    events = _ramadan_hours(params, config, tz)

    def hours_on(day: dt.date) -> Sequence[Hours]:
        version = version_in_force(versions, day)
        if version is not None:
            return version.schedule.hours("ramadan")
        return [hours for (start, end), hours in events if local_date(start) <= day < local_date(end)]

    groups: dict[int, list[Episode]] = {}
    for episode in case.episodes:
        groups.setdefault(version_index(versions, _episode_day(episode, tz)), []).append(episode)
    parts: list[str] = []
    for index, episodes in sorted(groups.items(), key=lambda g: _episode_day(g[1][0], tz)):
        if index >= 0:
            version = versions[index]
            windows = version.schedule.hours("ramadan")
            basis = f"{_schedule_basis(version)}, which keeps {hours_text(windows)} on Ramadan workdays"
            what = "Ramadan schedule"
        else:
            shown = sorted({hours for _, hours in events})
            days = sorted({_episode_day(e, tz) for e in episodes})
            fallback = f"the Ramadan working hours on the calendar event ({hours_text(shown)})"
            basis = _fallback(versions, fallback, days)
            what = "Ramadan working-hours"
        overruns = _overruns(episodes, tz, hours_on, what)
        detail = f"The unit was {overruns}" if overruns else "The unit ran outside those hours"
        parts.append(f"{basis}. {detail}")
    lead = config.context.precool_min
    return ". ".join(parts) + f"; cooling may start {lead} min before a window opens."


# --- Registry ---------------------------------------------------------------------------

_AHU_MODE_ROLES = ("occ", "oad_cmd", "hcv_cmd")

REGISTRY: tuple[RuleSpec, ...] = (
    RuleSpec(
        id="ahu_sat_high_cooling_saturated",
        code="APAR-R19",
        title="Supply air too warm with the cooling valve fully open",
        equipment=Label.AHU,
        diagnosis=Diagnosis.COOLING_CAPACITY,
        source="NISTIR 7365 APAR R13 and R19",
        required=("sat", "sat_sp", "ccv_cmd", "fan"),
        optional=_AHU_MODE_ROLES,
        unit="degC",
        scale=4.0,
        symptom="supply air stayed above its setpoint while the cooling valve was fully open",
        causes=(
            "insufficient chilled-water flow or temperature",
            "fouled or undersized cooling coil",
            "cooling valve stuck part-closed",
            "supply-air sensor reading high",
        ),
        condition=_sat_high_cooling_saturated,
    ),
    RuleSpec(
        id="ahu_sat_below_mat_valve_closed",
        code="APAR-R1-R7L",
        title="Supply air colder than mixed air with the cooling valve closed",
        equipment=Label.AHU,
        diagnosis=Diagnosis.COOLING_VALVE_LEAK,
        source="NISTIR 7365 APAR R1 and R7 (low side)",
        required=("sat", "mat", "ccv_cmd", "fan"),
        optional=_AHU_MODE_ROLES,
        unit="degC",
        scale=4.0,
        symptom="air left the unit colder than it entered although no coil was asked to cool",
        causes=("cooling valve leaking or stuck open", "supply-air or mixed-air sensor bias"),
        condition=_sat_below_mat_valve_closed,
    ),
    RuleSpec(
        id="ahu_sat_above_mat_coil_off",
        code="APAR-R7H",
        title="Supply air warmer than mixed air plus fan heat during free cooling",
        equipment=Label.AHU,
        diagnosis=Diagnosis.TEMPERATURE_SENSOR,
        source="NISTIR 7365 APAR R7 (high side)",
        required=("sat", "mat", "ccv_cmd", "oad_cmd", "fan"),
        optional=("occ", "hcv_cmd"),
        unit="degC",
        scale=4.0,
        symptom="supply air read warmer than mixed air plus fan heat while only the economiser was cooling",
        causes=("supply-air sensor reading high", "mixed-air sensor reading low", "heating valve leaking"),
        condition=_sat_above_mat_coil_off,
    ),
    RuleSpec(
        id="ahu_oa_fraction_off_minimum",
        code="APAR-R2-R18",
        title="Outdoor-air fraction far from its design minimum",
        equipment=Label.AHU,
        diagnosis=Diagnosis.OA_DAMPER,
        source="NISTIR 7365 APAR R2 and R18",
        required=("mat", "rat", "oat", "ccv_cmd", "oad_cmd", "fan"),
        optional=("occ", "hcv_cmd"),
        unit="fraction",
        scale=0.5,
        symptom="the outdoor-air fraction computed from temperatures was far from the design minimum "
        "while the damper was at its minimum position",
        causes=(
            "outdoor-air damper stuck or leaking",
            "damper linkage slipped",
            "mixed, return or outdoor air sensor bias",
        ),
        condition=_oa_fraction_off_minimum,
    ),
    RuleSpec(
        id="ahu_mat_not_oat_full_economizer",
        code="APAR-R10",
        title="Mixed air differs from outdoor air with the damper fully open",
        equipment=Label.AHU,
        diagnosis=Diagnosis.OA_DAMPER,
        source="NISTIR 7365 APAR R10",
        required=("mat", "oat", "ccv_cmd", "oad_cmd", "fan"),
        optional=("occ", "hcv_cmd"),
        unit="degC",
        scale=4.0,
        symptom="mixed air did not match outdoor air although the damper was commanded fully open",
        causes=(
            "outdoor-air damper not opening fully",
            "return damper leaking",
            "mixed or outdoor air sensor bias",
        ),
        condition=_mat_not_oat_full_economizer,
    ),
    RuleSpec(
        id="ahu_mat_outside_oa_ra_range",
        code="APAR-R26-R27",
        title="Mixed air outside the range of outdoor and return air",
        equipment=Label.AHU,
        diagnosis=Diagnosis.TEMPERATURE_SENSOR,
        source="NISTIR 7365 APAR R26 and R27",
        required=("mat", "rat", "oat", "fan"),
        optional=("occ", "ccv_cmd", "oad_cmd", "hcv_cmd"),
        unit="degC",
        scale=4.0,
        symptom="mixed air read colder or warmer than both of the air streams it is mixed from",
        causes=("mixed, return or outdoor air sensor bias or misplacement",),
        condition=_mat_outside_oa_ra_range,
    ),
    RuleSpec(
        id="ahu_fan_on_unoccupied",
        code="SCHED-FAN",
        title="Supply fan running while the system is unoccupied",
        equipment=Label.AHU,
        diagnosis=Diagnosis.SCHEDULE,
        source="Barid (first principles); APAR's occupancy gating applied in reverse",
        required=("fan", "occ"),
        optional=(),
        unit="flag",
        scale=2.0,
        symptom="the supply fan ran while the controller reported the system unoccupied",
        causes=("manual override left on", "schedule error", "night cycling stuck on"),
        condition=_fan_on_unoccupied,
    ),
    RuleSpec(
        id="ahu_cooling_valve_not_closing",
        code="FB-CCV-CLOSE",
        title="Cooling valve open although commanded closed",
        equipment=Label.AHU,
        diagnosis=Diagnosis.COOLING_VALVE_LEAK,
        source="Barid (actuator feedback, first principles)",
        required=("ccv_cmd", "ccv_pos", "fan"),
        optional=("occ",),
        unit="fraction",
        scale=0.5,
        symptom="the cooling valve reported an open position while commanded fully closed",
        causes=("valve leaking past its seat or not seating", "actuator stuck", "feedback miscalibrated"),
        condition=_cooling_valve_not_closing,
    ),
    RuleSpec(
        id="ahu_cooling_valve_not_tracking",
        code="FB-CCV-TRACK",
        title="Cooling valve position does not follow its command",
        equipment=Label.AHU,
        diagnosis=Diagnosis.COOLING_VALVE_STUCK,
        source="Barid (actuator feedback, first principles)",
        required=("ccv_cmd", "ccv_pos", "fan"),
        optional=("occ",),
        unit="fraction",
        scale=0.5,
        symptom="the cooling valve position stayed away from its command while the valve was asked to open",
        causes=("valve or actuator stuck", "actuator undersized for the differential pressure"),
        condition=_cooling_valve_not_tracking,
    ),
    RuleSpec(
        id="ahu_oa_damper_feedback_mismatch",
        code="FB-OAD",
        title="Outdoor-air damper position does not follow its command",
        equipment=Label.AHU,
        diagnosis=Diagnosis.OA_DAMPER,
        source="Barid (actuator feedback, first principles)",
        required=("oad_cmd", "oad_pos", "fan"),
        optional=("occ",),
        unit="fraction",
        scale=0.5,
        symptom="the outdoor-air damper position stayed away from its command",
        causes=("damper stuck or linkage broken", "actuator failed", "feedback miscalibrated"),
        condition=_oa_damper_feedback_mismatch,
    ),
    RuleSpec(
        id="zone_too_cold",
        code="ZONE-COLD",
        title="Zone colder than its setpoint while served",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.OVERCOOLING,
        source="Barid (first principles), APAR temperature tolerance",
        required=("zone_temp", "fan"),
        optional=("occ",),
        unit="degC",
        scale=3.0,
        symptom="the zone stayed colder than its lower setpoint while its air handler was running",
        causes=(
            "supply air too cold for the load",
            "terminal damper stuck open",
            "setpoint mis-set",
            "zone sensor bias",
        ),
        condition=_zone_too_cold,
    ),
    RuleSpec(
        id="vav_damper_feedback_mismatch",
        code="FB-VAV",
        title="Terminal-unit damper does not follow its command",
        equipment=Label.VAV,
        diagnosis=Diagnosis.VAV_DAMPER,
        source="Barid (actuator feedback, first principles)",
        required=("damper_cmd", "damper_pos", "fan"),
        optional=("occ",),
        unit="fraction",
        scale=0.5,
        symptom="the terminal-unit damper position stayed away from its command",
        causes=("damper stuck", "actuator failed", "feedback miscalibrated"),
        condition=_vav_damper_feedback_mismatch,
    ),
    RuleSpec(
        id="ets_low_delta_t",
        code="DC-LOWDT",
        title="Low chilled-water temperature difference at the energy transfer station",
        equipment=Label.ETS,
        diagnosis=Diagnosis.LOW_DELTA_T,
        source="Barid (first principles, district-cooling practice)",
        required=("chws_temp", "chwr_temp"),
        optional=("chw_flow",),
        unit="degC",
        scale=4.0,
        symptom="chilled water returned too little warmer than it was supplied while under load",
        causes=(
            "coil valves bypassing or three-way valves left open",
            "fouled heat exchanger",
            "supply-air setpoints set too low",
        ),
        condition=_ets_low_delta_t,
    ),
    RuleSpec(
        id="zone_overcooled_unscheduled",
        code="CTX-UNSCHED",
        title="Zone cooled below its setpoint while none of its rooms is scheduled",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.OVERCOOLING,
        source="Barid (graph context: timetable)",
        required=("zone_temp",),
        optional=("fan",),
        unit="degC",
        scale=3.0,
        symptom="the zone was cooled below its comfort setpoint while no class was scheduled "
        "in any of its rooms",
        causes=(
            "zone left in occupied mode with a lowered setpoint",
            "terminal unit not following the timetable",
            "occupancy schedule out of date",
        ),
        condition=_zone_overcooled_unscheduled,
    ),
    RuleSpec(
        id="ahu_cooling_on_weekend",
        code="CTX-WEEKEND",
        title="Cooling on a weekend or public holiday with nothing scheduled",
        equipment=Label.AHU,
        diagnosis=Diagnosis.SCHEDULE,
        source="Barid (graph context: calendar and timetable)",
        required=("fan",),
        optional=("ccv_cmd",),
        unit="fraction",
        scale=1.0,
        symptom="the unit cooled on a weekend or holiday when no room it serves had a class",
        causes=("weekly schedule includes the weekend", "holiday calendar not loaded", "manual override"),
        condition=_cooling_on_weekend,
        explain=_explain_weekend,
    ),
    RuleSpec(
        id="ahu_cooling_ramadan_offhours",
        code="CTX-RAMADAN",
        title="Cooling outside Ramadan working hours",
        equipment=Label.AHU,
        diagnosis=Diagnosis.SCHEDULE,
        source="Barid (graph context: calendar and timetable)",
        required=("fan",),
        optional=("ccv_cmd",),
        unit="fraction",
        scale=1.0,
        symptom="the unit cooled during Ramadan outside the shortened working hours, with no class scheduled",
        causes=("Ramadan schedule not loaded into the controller",),
        condition=_cooling_ramadan_offhours,
        explain=_explain_ramadan,
    ),
)

_BY_ID = {rule.id: rule for rule in REGISTRY}


def rules_for(ids: Sequence[str] | None = None) -> tuple[RuleSpec, ...]:
    """The rules to run: all of them, or the named ones in registry order."""
    if ids is None:
        return REGISTRY
    unknown = sorted(set(ids) - _BY_ID.keys())
    if unknown:
        msg = f"unknown rule id(s): {', '.join(unknown)}"
        raise KeyError(msg)
    return tuple(rule for rule in REGISTRY if rule.id in set(ids))
