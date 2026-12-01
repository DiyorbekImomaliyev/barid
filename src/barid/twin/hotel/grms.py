"""The guest-room management system (GRMS): ASHRAE 90.1-2019 addendum bk, section 6.4.3.3.5.

90.1 is the reference standard here; its adoption for hotels in Qatar is not verified, so the
twin follows it as a reference, not as local law. Each guest room has three modes:

* **Rented and unoccupied.** Within ``rented_unoccupied.after_min`` (20) minutes of all
  occupants leaving, the cooling set point rises at least 4 degF (``rise_k``, 2.5 K) above
  the occupant set point.
* **Unrented and unoccupied.** The set point resets to ``unrented.setpoint_c`` (80 degF,
  26.7 degC, or higher; the hotel uses 28 degC), and the room's fresh-air damper closes:
  within ``unrented.after_min`` (20) minutes when the networked system
  (the PMS link) shows the room unrented, otherwise after ``fallback_after_h`` (16) hours of
  continuous vacancy, which is all a GRMS without the PMS link can do.
* **Return.** Set points return as soon as occupancy is sensed (a key card in the slot), or
  up to ``pre_arrival_min`` (60) minutes before a scheduled arrival (exception 1). The PMS
  feed carries no arrival time, so the scheduled arrival is the hotel's check-in time.

A networked GRMS that loses its PMS link (planted fault H1) falls back to treating every room
as rented: the rented setback still works, but an unsold room never reaches the unrented set
point, which breaks the 16-hour rule. A GRMS built without the link applies that rule itself.

Dehumidification stays allowed when a room is unoccupied, rented or not (exception 2): above
the humidity cap the fan coil runs to dry the room while the set point stays set back. That
needs the room's humidity, a state of the heat and moisture balance, so the hourly
simulation decides it; this module says when it is allowed.

The logic runs on the GRMS clock (10-minute steps) over the whole period, room by room and
vectorised over time. The heat balance then reads each hour's time-weighted means; the
published room trends keep the 10-minute changes, so a rule can check the 20-minute timing.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from barid.twin.hotel.scenario import HotelScenario
from barid.twin.hotel.stays import Clock, Occupants, RoomUse
from barid.twin.scenario import Scenario

__all__ = ["GuestControls", "RoomFaults", "RoomSteps", "guest_controls", "room_faults", "room_steps"]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]


@dataclass(frozen=True, slots=True)
class RoomFaults:
    """How the planted faults in force change one room's control, per GRMS step."""

    link_up: BoolArray | bool
    """The PMS link works (read only by a networked GRMS)."""
    rented_after: IntArray | int
    """Steps of vacancy before the rented-unoccupied setback."""
    interlock: BoolArray | bool
    """The balcony door contact stops the fan coil."""
    humidity_guard: BoolArray | bool
    """Unoccupied dehumidification is enabled."""


@dataclass(frozen=True, slots=True)
class RoomSteps:
    """One room's control on the GRMS clock."""

    people: FloatArray
    occupied: BoolArray
    setpoint: FloatArray
    door: BoolArray
    cooling: BoolArray
    """The fan coil may cool (false while an interlocked balcony door is open)."""
    fresh_air: BoolArray
    """The room's fresh-air damper is open (it closes with the unrented set point)."""
    humidity_guard: BoolArray


@dataclass(frozen=True, slots=True)
class GuestControls:
    """Hourly means of every guest room's control: ``[hour, room]`` arrays for the heat balance."""

    setpoint: npt.NDArray[np.float32]
    people: npt.NDArray[np.float32]
    occupied: npt.NDArray[np.float32]
    door: npt.NDArray[np.float32]
    cooling: npt.NDArray[np.float32]
    fresh_air: npt.NDArray[np.float32]
    dehumidify_allowed: BoolArray
    """Unoccupied for most of the hour, with the humidity guard enabled."""


def _mark(n: int, intervals: Iterable[tuple[int, int]]) -> BoolArray:
    diff = np.zeros(n + 1, dtype=np.int64)
    for start, end in intervals:
        if end > start:
            diff[max(start, 0)] += 1
            diff[min(end, n)] -= 1
    return np.cumsum(diff[:-1]) > 0


def _since(flag: BoolArray) -> IntArray:
    """Steps since ``flag`` was last true: 0 where it is true, counting up after."""
    index = np.arange(len(flag))
    last = np.maximum.accumulate(np.where(flag, index, -(10**9)))
    return index - last


def _held(values: FloatArray, flag: BoolArray, initial: float) -> FloatArray:
    """``values`` where ``flag``, carried forward from the last flagged step elsewhere."""
    index = np.arange(len(flag))
    last = np.maximum.accumulate(np.where(flag, index, -1))
    return np.where(last >= 0, values[np.maximum(last, 0)], initial)


def _during(clock: Clock, scenario: Scenario) -> BoolArray:
    steps = np.zeros(clock.n_steps, dtype=bool)
    first = clock.at(clock.day_of(scenario.start), 0)
    last = clock.at(clock.day_of(scenario.end) + 1, 0)
    steps[max(first, 0) : min(last, clock.n_steps)] = True
    return steps


def room_faults(hotel: HotelScenario, clock: Clock, room: int, active: Iterable[Scenario]) -> RoomFaults:
    """The fault effects on guest room ``room`` from the planted scenarios in ``active``."""
    grms = hotel.grms
    step = grms.step_minutes
    link_up: BoolArray | bool = True
    rented_after: IntArray | int = grms.rented_unoccupied.after_min // step
    interlock: BoolArray | bool = grms.door_interlock
    guard: BoolArray | bool = True
    number = hotel.guest_rooms[room].number
    for s in active:
        if number not in {r.number for r in hotel.rooms_of(s)}:
            continue
        when = _during(clock, s)
        if s.kind == "pms_link_down":
            link_up = link_up & ~when
        elif s.kind == "rented_setback_delay":
            rented_after = np.where(when, int(s.number("after_min")) // step, rented_after)
        elif s.kind == "door_interlock_failed":
            interlock = interlock & ~when
        elif s.kind == "dehumidify_disabled":
            guard = guard & ~when
    return RoomFaults(link_up=link_up, rented_after=rented_after, interlock=interlock, humidity_guard=guard)


def room_steps(hotel: HotelScenario, clock: Clock, use: RoomUse, faults: RoomFaults) -> RoomSteps:
    """The GRMS's set point for one room at every step of the period."""
    grms, n = hotel.grms, clock.n_steps
    step = grms.step_minutes
    people_diff = np.zeros(n + 1)
    for start, end, count in use.presence:
        people_diff[start] += count
        people_diff[end] -= count
    people = np.cumsum(people_diff[:-1])
    occupied = people > 0
    rented_stays = [s for s in use.stays if s.status == "rented"]
    rented = _mark(n, ((s.check_in, s.check_out) for s in rented_stays))
    occupant = np.full(n, grms.default_comfort_c)
    for s in rented_stays:
        occupant[s.check_in : s.check_out] = s.setpoint_c
    pre_arrival = _mark(
        n,
        (
            (
                clock.at(clock.day_of(s.arrive), hotel.building.check_in) - grms.pre_arrival_min // step,
                s.check_in,
            )
            for s in rented_stays
        ),
    )
    held = _held(occupant, occupied, grms.default_comfort_c)
    vacant_for = _since(occupied)
    unused_for = _since(occupied | rented | pre_arrival)
    rise = grms.rented_unoccupied.rise_k
    unrented_sp = grms.unrented.setpoint_c
    networked = np.where(
        occupied,
        occupant,
        np.where(
            rented,
            occupant + np.where(vacant_for > faults.rented_after, rise, 0.0),
            np.where(
                pre_arrival,
                grms.default_comfort_c,
                np.where(unused_for > grms.unrented.after_min // step, unrented_sp, held),
            ),
        ),
    )
    as_rented = np.where(occupied, occupant, held + np.where(vacant_for > faults.rented_after, rise, 0.0))
    if grms.networked:
        setpoint = np.where(faults.link_up, networked, as_rented)
        unsold = (unused_for > grms.unrented.after_min // step) & faults.link_up
    else:
        unsold = vacant_for > round(grms.unrented.fallback_after_h * 60) // step
        setpoint = np.where(unsold, unrented_sp, as_rented)
    door = _mark(n, use.door)
    guard = np.broadcast_to(np.asarray(faults.humidity_guard), (n,))
    return RoomSteps(
        people=people,
        occupied=occupied,
        setpoint=setpoint,
        door=door,
        cooling=~(door & faults.interlock),
        fresh_air=~unsold,
        humidity_guard=guard,
    )


def _hourly(values: npt.NDArray[np.generic], clock: Clock) -> FloatArray:
    return values.reshape(-1, clock.steps_per_hour).astype(np.float64).mean(axis=1)


def guest_controls(hotel: HotelScenario, occupants: Occupants, active: Iterable[Scenario]) -> GuestControls:
    """Hourly control means of every guest room with the planted scenarios in ``active``."""
    clock = occupants.clock
    planted = list(active)
    hours, rooms = clock.n_steps // clock.steps_per_hour, len(occupants.rooms)
    names = ("sp", "pp", "oc", "dr", "co", "fa", "hg")
    out = {name: np.empty((hours, rooms), dtype=np.float32) for name in names}
    for r, use in enumerate(occupants.rooms):
        steps = room_steps(hotel, clock, use, room_faults(hotel, clock, r, planted))
        for name, values in (
            ("sp", steps.setpoint),
            ("pp", steps.people),
            ("oc", steps.occupied),
            ("dr", steps.door),
            ("co", steps.cooling),
            ("fa", steps.fresh_air),
            ("hg", steps.humidity_guard),
        ):
            out[name][:, r] = _hourly(values, clock)
    return GuestControls(
        setpoint=out["sp"],
        people=out["pp"],
        occupied=out["oc"],
        door=out["dr"],
        cooling=out["co"],
        fresh_air=out["fa"],
        dehumidify_allowed=(out["oc"] <= 0.5) & (out["hg"] >= 0.5),
    )
