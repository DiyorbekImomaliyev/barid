"""The hotel scenario: its topology, its 90.1 guest-room settings and its planted faults."""

from __future__ import annotations

from importlib import resources
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from barid.twin.hotel.scenario import (
    DEFAULT_HOTEL_SCENARIO,
    EIGHTY_DEGF_C,
    FOUR_DEGF_K,
    GUEST_FAULTS,
    HOTEL_FAULT_KINDS,
    HotelScenario,
    load_hotel_scenario,
)


def _raw() -> dict[str, Any]:
    text = resources.files("barid.twin").joinpath("scenarios", DEFAULT_HOTEL_SCENARIO).read_text("utf-8")
    return yaml.safe_load(text)


def test_the_tower_has_300_keys_on_25_guest_floors() -> None:
    hotel = load_hotel_scenario()
    rooms = hotel.guest_rooms
    assert len(rooms) == hotel.building.keys == 300
    assert len({r.number for r in rooms}) == 300
    assert {r.level for r in rooms} == set(hotel.building.guest_levels)
    assert len(hotel.building.guest_levels) == 25
    assert {r.riser for r in rooms} == {riser.id for riser in hotel.building.guest_tower.risers}


def test_the_guest_room_settings_meet_the_reference_standard() -> None:
    grms = load_hotel_scenario().grms
    assert grms.rented_unoccupied.rise_k >= FOUR_DEGF_K
    assert grms.rented_unoccupied.after_min <= 20
    assert grms.unrented.setpoint_c >= EIGHTY_DEGF_C
    assert grms.unrented.after_min <= 20
    assert grms.unrented.fallback_after_h <= 16
    assert grms.pre_arrival_min <= 60
    assert grms.humidity.release_pct < grms.humidity.cap_pct < grms.humidity.alarm_pct


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("grms", "rented_unoccupied", "rise_k"), 2.0),
        (("grms", "rented_unoccupied", "after_min"), 30),
        (("grms", "unrented", "setpoint_c"), 26.0),
        (("grms", "unrented", "fallback_after_h"), 20),
        (("building", "keys"), 299),
    ],
)
def test_settings_outside_the_standard_are_rejected(path: tuple[str, ...], value: object) -> None:
    raw = _raw()
    node = raw
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    with pytest.raises(ValidationError):
        HotelScenario.model_validate(raw)


def test_every_planted_fault_is_known_and_guest_faults_fall_in_the_trend_window() -> None:
    hotel = load_hotel_scenario()
    assert [s.id for s in hotel.scenarios] == [f"H{i}" for i in range(1, 9)]
    assert {s.kind for s in hotel.scenarios} <= HOTEL_FAULT_KINDS
    for s in hotel.scenarios:
        if s.kind in GUEST_FAULTS:
            assert hotel.grms.trend_from <= s.start <= s.end <= hotel.end
            assert hotel.rooms_of(s)


def test_the_pool_cover_is_a_dated_work_order_on_the_pool_hall_unit() -> None:
    hotel = load_hotel_scenario()
    [fix] = hotel.interventions
    assert (fix.id, fix.kind, fix.fixes, fix.entities["equipment"]) == (
        "I3",
        "pool_cover",
        None,
        ("HTL-AHU-POOL",),
    )
    assert fix.windows("hours") == ((0, 420), (1260, 1440))
    assert fix.period("baseline")[1] < fix.date == fix.reporting[0] <= fix.reporting[1] <= hotel.end
    assert fix.meter == hotel.building.chw_meter_id


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"entities": {"equipment": ["HTL-AHU-LOBBY"]}}, "pool hall unit"),
        ({"params": {"hours": [["21:00", "24:00"]], "evaporation_cut": 1.5}}, "evaporation_cut"),
        ({"date": "2024-06-01"}, "baseline must fall in the period, before the work"),
        ({"id": "H3"}, "share the id"),
        ({"entities": {"equipment": ["HTL-AHU-POOL"], "rooms": ["HTL-NOWHERE"]}}, "unknown rooms id"),
    ],
)
def test_a_work_order_that_cannot_be_measured_or_does_not_fit_is_rejected(
    change: dict[str, object], problem: str
) -> None:
    raw = _raw()
    raw["interventions"][0] |= change
    with pytest.raises(ValidationError, match=problem):
        HotelScenario.model_validate(raw)


def test_a_guest_fault_outside_the_trend_window_is_rejected() -> None:
    raw = _raw()
    h2 = next(s for s in raw["scenarios"] if s["id"] == "H2")
    h2["start"] = "2025-08-09"
    with pytest.raises(ValidationError, match="trend"):
        HotelScenario.model_validate(raw)


def test_the_door_interlock_fault_touches_balcony_rooms_only() -> None:
    hotel = load_hotel_scenario()
    h8 = next(s for s in hotel.scenarios if s.kind == "door_interlock_failed")
    rooms = hotel.rooms_of(h8)
    assert rooms
    assert all(r.balcony for r in rooms)
