"""The guest-room control, timed against ASHRAE 90.1-2019 addendum bk (6.4.3.3.5).

Each test builds one room's day by hand on the 10-minute GRMS clock, so every timing is
checked to the step: the rise within 20 minutes of the guest leaving, the unrented set point
within 20 minutes of check-out (or 16 hours of vacancy without the PMS link), the return 60
minutes before the scheduled arrival, and the faults that break them.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import numpy.typing as npt
import pytest

from barid.twin.hotel.grms import RoomFaults, RoomSteps, room_steps
from barid.twin.hotel.scenario import EIGHTY_DEGF_C, FOUR_DEGF_K, HotelScenario, load_hotel_scenario
from barid.twin.hotel.stays import Clock, RoomUse, Stay

DAY0 = dt.date(2026, 9, 1)
CLOCK = Clock(start=DAY0, days=5, step_minutes=10)
GUEST_SP = 22.0


def _at(day: int, hh: int, mm: int = 0) -> int:
    return CLOCK.at(day, hh * 60 + mm)


@pytest.fixture(scope="module")
def hotel() -> HotelScenario:
    return load_hotel_scenario()


def _faults(
    *,
    link_up: bool = True,
    rented_after: int = 2,
    interlock: bool = True,
    humidity_guard: npt.NDArray[np.bool_] | bool = True,
) -> RoomFaults:
    return RoomFaults(
        link_up=link_up, rented_after=rented_after, interlock=interlock, humidity_guard=humidity_guard
    )


def _stay(arrive_day: int, depart_day: int, check_in: int, check_out: int) -> Stay:
    return Stay(
        room=0,
        status="rented",
        arrive=DAY0 + dt.timedelta(days=arrive_day),
        depart=DAY0 + dt.timedelta(days=depart_day),
        guests=2,
        check_in=check_in,
        check_out=check_out,
        setpoint_c=GUEST_SP,
    )


def _one_stay(hotel: HotelScenario, faults: RoomFaults, door: tuple[tuple[int, int], ...] = ()) -> RoomSteps:
    """Check-in 15:30 on day 1, out 09:00-13:00 on day 2, check-out 11:00 on day 3."""
    stay = _stay(1, 3, _at(1, 15, 30), _at(3, 11))
    presence = ((_at(1, 15, 30), _at(2, 9), 2), (_at(2, 13), _at(3, 11), 2))
    return room_steps(hotel, CLOCK, RoomUse(stays=(stay,), presence=presence, door=door), faults)


def test_the_set_point_rises_4_degf_within_20_minutes_of_the_guest_leaving(hotel: HotelScenario) -> None:
    sp = _one_stay(hotel, _faults()).setpoint
    left = _at(2, 9)
    assert sp[left - 1] == GUEST_SP
    assert sp[left + 1] == GUEST_SP  # 10 minutes after
    assert sp[left + 2] >= GUEST_SP + FOUR_DEGF_K  # 20 minutes after
    assert np.all(sp[left + 2 : _at(2, 13)] >= GUEST_SP + FOUR_DEGF_K)


def test_the_set_point_returns_as_soon_as_the_guest_is_back(hotel: HotelScenario) -> None:
    sp = _one_stay(hotel, _faults()).setpoint
    assert sp[_at(2, 13)] == GUEST_SP


def test_an_unrented_room_reaches_80_degf_within_20_minutes_of_check_out(hotel: HotelScenario) -> None:
    sp = _one_stay(hotel, _faults()).setpoint
    out = _at(3, 11)
    assert sp[out + 1] < EIGHTY_DEGF_C
    assert np.all(sp[out + 2 :] >= EIGHTY_DEGF_C)


def test_the_room_returns_60_minutes_before_the_scheduled_arrival(hotel: HotelScenario) -> None:
    steps = _one_stay(hotel, _faults())
    sp, check_in = steps.setpoint, hotel.building.check_in
    scheduled = CLOCK.at(1, check_in)
    assert sp[scheduled - 7] >= EIGHTY_DEGF_C  # 70 minutes before: still unrented
    assert sp[scheduled - 6] == hotel.grms.default_comfort_c  # 60 minutes before
    assert sp[scheduled - 6] < EIGHTY_DEGF_C
    assert steps.fresh_air[scheduled - 6]
    assert not steps.fresh_air[scheduled - 7]


def test_an_unsold_room_closes_its_fresh_air_and_rented_rooms_keep_it(hotel: HotelScenario) -> None:
    steps = _one_stay(hotel, _faults())
    assert np.all(steps.fresh_air[_at(1, 15, 30) : _at(3, 11)])
    assert not steps.fresh_air[_at(3, 12)]


def test_without_the_pms_link_a_standalone_grms_waits_16_hours(hotel: HotelScenario) -> None:
    standalone = hotel.model_copy(update={"grms": hotel.grms.model_copy(update={"networked": False})})
    sp = _one_stay(standalone, _faults()).setpoint
    out = _at(3, 11)
    assert sp[out + 2] >= GUEST_SP + FOUR_DEGF_K  # rented setback still within 20 minutes
    assert sp[out + 95] < EIGHTY_DEGF_C  # 15 h 50 min after the last guest left
    assert sp[out + 96] >= EIGHTY_DEGF_C  # 16 hours after


def test_a_lost_pms_link_leaves_unsold_rooms_below_80_degf(hotel: HotelScenario) -> None:
    steps = _one_stay(hotel, _faults(link_up=False))
    out = _at(3, 11)
    assert steps.setpoint[out + 2] >= GUEST_SP + FOUR_DEGF_K
    assert np.all(steps.setpoint[out + 2 :] < EIGHTY_DEGF_C)
    assert np.all(steps.fresh_air)


def test_a_four_hour_delay_leaves_a_four_hour_absence_at_the_guest_set_point(hotel: HotelScenario) -> None:
    sp = _one_stay(hotel, _faults(rented_after=24)).setpoint
    assert np.all(sp[_at(2, 9) : _at(2, 13)] == GUEST_SP)


def test_an_open_balcony_door_stops_the_fan_coil_unless_the_interlock_failed(hotel: HotelScenario) -> None:
    door = ((_at(1, 17), _at(1, 18)),)
    working = _one_stay(hotel, _faults(), door)
    failed = _one_stay(hotel, _faults(interlock=False), door)
    assert not working.cooling[_at(1, 17) : _at(1, 18)].any()
    assert working.cooling[_at(1, 18)]
    assert failed.cooling.all()


def test_the_humidity_guard_follows_its_fault(hotel: HotelScenario) -> None:
    off = np.zeros(CLOCK.n_steps, dtype=bool)
    off[: CLOCK.steps_per_day] = True
    steps = _one_stay(hotel, _faults(humidity_guard=~off))
    assert not steps.humidity_guard[: CLOCK.steps_per_day].any()
    assert steps.humidity_guard[CLOCK.steps_per_day :].all()
