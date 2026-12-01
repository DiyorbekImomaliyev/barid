"""Hotel rules: guest rooms judged by their expected use, function rooms by their bookings, and
plant units against their own development period.

The guest-room rules follow ASHRAE 90.1-2019 addendum bk, section 6.4.3.3.5, a reference
standard (Qatar's adoption of 90.1 for hotels is not verified, so it is never called local
law). Each rule judges a room only inside the expected-use intervals it is bound to, read from
``agent_expected_use``; time the property-management system states nothing about is never
judged. Whether a rented room is occupied comes from its key-card occupancy point, not from
expected use. The binding queries are ``queries/rules/<id>.cypher``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from barid.fdd.config import FddConfig
from barid.fdd.context import local_index
from barid.fdd.episodes import FaultCase
from barid.fdd.expected import inside, local_stamp, minutes_to_next, row_number, uses
from barid.fdd.modes import minutes_in_state
from barid.fdd.spec import Diagnosis, RuleInput, RuleSpec, Verdict, verdict
from barid.schema import Label

__all__ = ["ARRIVING", "BOOKED", "HOTEL_RULES", "RENTED", "UNRENTED", "development_mask"]

UNRENTED = frozenset({"vacant", "out_of_order"})
RENTED = frozenset({"rented"})
BOOKED = frozenset({"booked"})
ARRIVING = frozenset({"rented", "arrival"})
"""States that open with a scheduled arrival: set points may return 60 minutes before them."""

_BK = "ASHRAE 90.1-2019 addendum bk, section 6.4.3.3.5 (a reference standard, not local law)"


def _index(inp: RuleInput) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(inp.frame.index)


def _off(inp: RuleInput, role: str) -> pd.Series:
    """True where a binary point reads off; everywhere when the role is not bound."""
    series = inp.get(role)
    if series is None:
        return pd.Series(True, index=inp.frame.index)
    return series < 0.5


def _before_arrival(inp: RuleInput) -> pd.Series:
    """Within the minutes before a scheduled arrival in which set points may already return."""
    gap = minutes_to_next(_index(inp), uses(inp.params), ARRIVING)
    return gap <= inp.config.guest_room.pre_arrival_min


def development_mask(index: pd.DatetimeIndex, days: int) -> pd.Series:
    """Samples in the first ``days`` days of the data: the period a unit's own baseline is read from."""
    if not len(index):
        return pd.Series(np.zeros(0, dtype=bool), index=index)
    return pd.Series(index < index[0] + pd.Timedelta(days=days), index=index)


# --- Guest rooms ---------------------------------------------------------------------------


def _unrented_setback(inp: RuleInput) -> Verdict:
    room = inp.config.guest_room
    unrented = inside(_index(inp), uses(inp.params), UNRENTED)
    empty = unrented & (inp["occ"] < 0.5)
    due = empty & (minutes_in_state(empty, inp.step) >= room.setback_min)
    evaluable = due & _off(inp, "dehum") & ~_before_arrival(inp)
    return verdict(evaluable, room.unrented_setpoint_c - room.setpoint_tolerance_k - inp["setpoint"])


def _rented_setback(inp: RuleInput) -> Verdict:
    room = inp.config.guest_room
    stay = row_number(_index(inp), uses(inp.params), RENTED)
    occ, setpoint = inp["occ"], inp["setpoint"]
    rented = stay >= 0
    occupant_setpoint = setpoint.where(rented & (occ >= 0.5)).groupby(stay).ffill()
    away = rented & (occ < 0.5)
    due = away & (minutes_in_state(away, inp.step) >= room.setback_min)
    evaluable = due & occupant_setpoint.notna() & _off(inp, "dehum") & ~_before_arrival(inp)
    excess = occupant_setpoint + room.rented_rise_k - room.setpoint_tolerance_k - setpoint
    return verdict(evaluable, excess)


UNSOLD_EXHAUST_CAUSE = (
    "bathroom exhaust drawing humid outdoor air into an unsold room whose fresh air is shut"
)
"""Why an empty room grows humid with nothing wrong in its own controls: once it is unsold its fresh
air shuts while its bathroom exhaust keeps drawing air, and the make-up air comes from outdoors."""
UNSOLD_EXHAUST_REPAIR = (
    "Keep dry fresh air going into {place} on unsold nights, or turn the bathroom exhaust down"
)
"""The repair of :data:`UNSOLD_EXHAUST_CAUSE`. A card leads with it when most of its findings began
in an unsold room the night after a check-out (:func:`barid.fdd.hotel_cards.after_checkout`)."""


def _humidity_high(inp: RuleInput) -> Verdict:
    rh_pct = inp["rh"] * 100.0
    return verdict(rh_pct.notna(), rh_pct - inp.config.guest_room.humidity_alarm_pct)


def _door_open_cooling(inp: RuleInput) -> Verdict:
    """Whole hours: a GRMS trends the fan-coil valve as hourly means, so a door that closes late in
    an hour leaves that hour's mean open although the interlock worked. An hour counts when the
    door stood open throughout it and the valve still averaged open."""
    door, valve = inp["door"], inp["valve"]
    hour = _index(inp).floor("h")
    open_all_hour = pd.Series((door >= 0.5).astype(float).groupby(hour).transform("min")) >= 1.0
    known_all_hour = pd.Series(door.notna().astype(float).groupby(hour).transform("min")) >= 1.0
    return verdict(known_all_hour & valve.notna(), valve - inp.config.apar.eps_cc, also=open_all_hour)


# --- Function rooms ------------------------------------------------------------------------


def _local_day_start(value: object, tz: str) -> pd.Timestamp | None:
    return local_stamp(value, tz) if value is not None else None


def _unbooked_cooling(inp: RuleInput) -> Verdict:
    space, apar = inp.config.function_space, inp.config.apar
    index = _index(inp)
    tz = inp.text("tz", inp.config.context.timezone)
    allowed = np.zeros(len(index), dtype=bool)
    for use in uses(inp.params):
        if use.state in BOOKED:
            lo = use.start - pd.Timedelta(minutes=space.precool_min)
            hi = use.end + pd.Timedelta(minutes=space.after_min)
            allowed[(index >= lo) & (index < hi)] = True
    first = _local_day_start(inp.params.get("known_from"), tz)
    last = _local_day_start(inp.params.get("known_until"), tz)
    known = (
        pd.Series((index >= first) & (index < last + pd.Timedelta(days=1)), index=index)
        if first is not None and last is not None
        else pd.Series(False, index=index)
    )
    fan = inp["fan"]
    running = fan > 0.5
    valve = inp.get("ccv_cmd")
    effort = valve.clip(lower=0.0) if valve is not None else running.astype(float)
    unbooked = running & ~pd.Series(allowed, index=index) & (effort > apar.eps_cc)
    return verdict(known & fan.notna(), effort.where(unbooked, -1.0))


# --- Plant units against their own development period --------------------------------------


def _heating_and_cooling(inp: RuleInput) -> Verdict:
    apar, learned = inp.config.apar, inp.config.learned
    hcv, ccv = inp["hcv_cmd"], inp["ccv_cmd"]
    running = inp["fan"] > 0.5
    overlap = pd.Series(np.minimum(hcv - apar.eps_hc, ccv - apar.eps_cc), index=hcv.index)
    development = development_mask(_index(inp), learned.development_days)
    ran = int((running & development).sum())
    both = int((running & development & (overlap > 0)).sum())
    by_design = bool(inp.params.get("reheat_by_design")) or (ran > 0 and both >= learned.reheat_share * ran)
    if by_design:
        return verdict(pd.Series(False, index=hcv.index), overlap)
    return verdict(running & ~development, overlap)


def _reduction_lost(inp: RuleInput) -> Verdict:
    learned = inp.config.learned
    speed = inp["fan_speed"]
    index = _index(inp)
    hour = pd.Series(local_index(index, inp.text("tz", inp.config.context.timezone)).hour, index=index)
    development = development_mask(index, learned.development_days) & speed.notna()
    profile = speed.loc[development].groupby(hour.loc[development]).median()
    never = pd.Series(False, index=index)
    if profile.empty or float(profile.median()) - float(profile.min()) <= learned.speed_band:
        return verdict(never, speed)
    floor = float(profile.min())
    reduced_hours = profile.index[(profile <= floor + learned.speed_band).to_numpy()]
    evaluable = ~development & hour.isin(reduced_hours) & speed.notna()
    return verdict(evaluable, speed - floor - learned.speed_band)


# --- Notes ---------------------------------------------------------------------------------


def _states_in(params: Mapping[str, object], case: FaultCase, states: frozenset[str]) -> str:
    rows = [
        u
        for u in uses(params)
        if u.state in states and any(u.start <= e.end and u.end > e.start for e in case.episodes)
    ]
    refs = sorted({u.ref for u in rows if u.ref})
    shown = ", ".join(refs[:3]) + (f" and {len(refs) - 3} more" if len(refs) > 3 else "")
    stated = " or ".join(sorted({u.state.replace("_", " ") for u in rows})) or "unknown"
    return f"the PMS stated the room {stated}" + (f" ({shown})" if shown else "")


def _room(params: Mapping[str, object]) -> str:
    return f"Room {params.get('number') or params.get('room')}"


def _explain_unrented(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    room = config.guest_room
    return (
        f"{_room(params)}: {_states_in(params, case, UNRENTED)}, the key card showed nobody in it, and "
        f"the set point stayed below {room.unrented_setpoint_c:.1f} degC more than {room.setback_min} min "
        f"later. Follows {_BK}."
    )


def _explain_rented(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    room = config.guest_room
    return (
        f"{_room(params)}: {_states_in(params, case, RENTED)}; the guest's key card was out and the set "
        f"point had not risen {room.rented_rise_k:.1f} K above the guest's own within {room.setback_min} "
        f"min. Follows {_BK}: at least 4 degF (about 2.2 K) higher within 20 minutes of the guest leaving."
    )


def _explain_booked(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    space = config.function_space
    rooms = params.get("spaces")
    served = (
        ", ".join(str(r) for r in rooms) if isinstance(rooms, Sequence) and not isinstance(rooms, str) else ""
    )
    return (
        f"Judged against the bookings of {served or 'the rooms it serves'} from "
        f"{params.get('known_from')} to {params.get('known_until')}, allowing {space.precool_min} min "
        f"before and {space.after_min} min after each booking."
    )


def _explain_room(params: Mapping[str, object], config: FddConfig, case: FaultCase) -> str:
    del config, case
    return f"{_room(params)}."


def _humidity_persistence(config: FddConfig) -> float:
    return float(config.guest_room.humidity_persistence_min)


HOTEL_RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        id="guest_room_unrented_setback",
        code="BK-UNRENTED",
        title="Unrented guest room not set back to 80 degF",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.SETBACK,
        source=f"{_BK}: unrented and unoccupied",
        required=("setpoint", "occ"),
        optional=("dehum",),
        unit="degC",
        scale=4.0,
        symptom="an empty room the PMS showed unrented kept its cooling set point below 80 degF "
        "(26.7 degC) more than 20 minutes after it emptied",
        causes=(
            "PMS link to the GRMS down, so every room looks rented",
            "unrented set point mis-set in the GRMS",
            "room controller offline or overridden",
        ),
        repairs=(
            "Restore the PMS link to the GRMS for {place}",
            "Reset the unrented set point in the GRMS for {place}",
            "Bring the room controllers of {place} back online and clear their overrides",
        ),
        condition=_unrented_setback,
        explain=_explain_unrented,
        expected_use=UNRENTED,
    ),
    RuleSpec(
        id="guest_room_rented_setback",
        code="BK-RENTED",
        title="Rented guest room not set back while the guest is out",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.SETBACK,
        source=f"{_BK}: rented and unoccupied",
        required=("setpoint", "occ"),
        optional=("dehum",),
        unit="degC",
        scale=3.0,
        symptom="the set point of a rented room did not rise 4 degF (about 2.2 K) above the guest's own "
        "within 20 minutes of the key card going out",
        causes=(
            "setback delay configured in hours, not minutes",
            "occupancy sensor or key-card switch faulty",
            "setback offset set below 4 degF",
        ),
        repairs=(
            "Set the setback delay in minutes, not hours, for {place}",
            "Repair the occupancy sensor or key-card switch of {place}",
            "Raise the setback offset to at least 4 degF for {place}",
        ),
        condition=_rented_setback,
        explain=_explain_rented,
        expected_use=RENTED,
    ),
    RuleSpec(
        id="function_space_unbooked_cooling",
        code="CTX-BOOKED",
        title="Function-room unit cooling with no booking",
        equipment=Label.AHU,
        diagnosis=Diagnosis.SCHEDULE,
        source="Barid (graph context: the hotel's events calendar)",
        required=("fan",),
        optional=("ccv_cmd",),
        unit="fraction",
        scale=1.0,
        symptom="the unit cooled the function rooms it serves although none of them was booked",
        causes=(
            "a fixed daily schedule left in the controller",
            "events calendar not linked to the BMS",
            "manual override after an event",
        ),
        repairs=(
            "Replace the fixed daily schedule of {place} with one that follows the bookings",
            "Link the events calendar to the BMS for {place}",
            "Release the manual override on {place} after each event",
        ),
        condition=_unbooked_cooling,
        explain=_explain_booked,
        expected_use=BOOKED,
    ),
    RuleSpec(
        id="ahu_simultaneous_heating_cooling",
        code="APAR-HC",
        title="Heating and cooling valves open together",
        equipment=Label.AHU,
        diagnosis=Diagnosis.SIMULTANEOUS_HEATING_COOLING,
        source="NISTIR 7365 APAR (a unit heating and cooling at once fits no operating mode); "
        "units that did so in their development period reheat by design and are not judged",
        required=("hcv_cmd", "ccv_cmd", "fan"),
        optional=(),
        unit="fraction",
        scale=0.5,
        symptom="the heating and cooling valves were both open while the fan ran, so the unit "
        "heated air it had just cooled",
        causes=(
            "heating valve stuck open or leaking",
            "heating and cooling loops fighting",
            "valve actuator failed",
        ),
        repairs=(
            "Free or replace the heating valve of {place}",
            "Separate the heating and cooling set points of {place} so the loops stop fighting",
            "Replace the valve actuator of {place}",
        ),
        condition=_heating_and_cooling,
    ),
    RuleSpec(
        id="mau_reduction_lost",
        code="LEARN-REDUCE",
        title="Fresh-air unit no longer reduced in its reduced hours",
        equipment=Label.MAU,
        diagnosis=Diagnosis.SCHEDULE,
        source="Barid (the unit's own development period: the hours its fan speed was lowest)",
        required=("fan_speed",),
        optional=(),
        unit="fraction",
        scale=0.5,
        symptom="the fan ran well above the reduced speed it kept in the same hours of its "
        "development period",
        causes=(
            "night reduction dropped by a replaced or reset controller",
            "time schedule lost",
            "speed override left on",
        ),
        repairs=(
            "Reload the night reduction into the controller of {place}",
            "Restore the time schedule of {place}",
            "Release the speed override on {place}",
        ),
        condition=_reduction_lost,
    ),
    RuleSpec(
        id="guest_room_humidity_high",
        code="RH-ALARM",
        title="Guest room above its humidity alarm",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.HUMIDITY,
        source="Barid (editable proposals: 60 % cap, 65 % alarm; not taken from a standard); "
        "ASHRAE 90.1-2019 addendum bk keeps dehumidification allowed in empty rooms (exception 2)",
        required=("rh",),
        optional=(),
        unit="%RH",
        scale=15.0,
        symptom="the room's relative humidity stayed above its alarm limit for four hours or more",
        causes=(
            "unoccupied dehumidification switched off",
            "fan coil not running in empty rooms",
            "outdoor air leaking in (door or window)",
            UNSOLD_EXHAUST_CAUSE,
        ),
        repairs=(
            "Switch unoccupied dehumidification back on for {place}",
            "Keep the fan coils of {place} running in empty hours",
            "Close and seal the doors and windows of {place}",
            UNSOLD_EXHAUST_REPAIR,
        ),
        condition=_humidity_high,
        explain=_explain_room,
        safety_floor=True,
        persists_for=_humidity_persistence,
    ),
    RuleSpec(
        id="guest_room_door_open_cooling",
        code="DOOR-ILK",
        title="Fan coil cooling with the balcony door open",
        equipment=Label.ZONE,
        diagnosis=Diagnosis.INTERLOCK,
        source="Barid (first principles: the GRMS's balcony-door interlock)",
        required=("door", "valve"),
        optional=(),
        unit="fraction",
        scale=0.5,
        symptom="the fan coil kept cooling while the balcony door stood open",
        causes=(
            "door contact failed or disconnected",
            "interlock disabled in the GRMS",
            "door contact misaligned",
        ),
        repairs=(
            "Repair or reconnect the door contacts of {place}",
            "Enable the door interlock in the GRMS for {place}",
            "Realign the door contacts of {place}",
        ),
        condition=_door_open_cooling,
        explain=_explain_room,
    ),
)
