"""The hotel rules: each fires on its fault, stays quiet on the clean case, and judges only inside
the expected-use states it is bound to."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from barid.fdd.config import FddConfig
from barid.fdd.episodes import Episode, find_episodes
from barid.fdd.expected import EXPECTED_USE, Use
from barid.fdd.rules import RuleInput, rules_for

TZ = "Asia/Qatar"
CONFIG = FddConfig()
TEN = pd.Timedelta(minutes=10)
HOUR = pd.Timedelta(hours=1)


def _index(start: str, hours: float, step: pd.Timedelta = TEN) -> pd.DatetimeIndex:
    return pd.date_range(pd.Timestamp(start, tz=TZ), periods=int(pd.Timedelta(hours=hours) / step), freq=step)


def _at(index: pd.DatetimeIndex, clock: str) -> pd.Timestamp:
    return pd.Timestamp(f"{index[0].date()} {clock}", tz=TZ)


def _use(state: str, start: str, end: str, space: str = "R1") -> Use:
    return Use(space, pd.Timestamp(start, tz=TZ), pd.Timestamp(end, tz=TZ), state, None, None)


def _episodes(
    rule_id: str,
    frame: pd.DataFrame,
    params: Mapping[str, object] | None = None,
    *,
    used: Sequence[Use] = (),
    step: pd.Timedelta = TEN,
) -> list[Episode]:
    (rule,) = rules_for([rule_id])
    roles = frame[[c for c in rule.roles if c in frame.columns]]
    payload = {**(params or {}), EXPECTED_USE: list(used)}
    verdict = rule.condition(RuleInput(roles, payload, CONFIG, step))
    assert verdict.evaluable.dtype == bool
    return find_episodes(verdict.condition, verdict.excess, step, rule.persistence(CONFIG))


# --- H1: unrented rooms reset to 80 F within 20 minutes ----------------------------------------


def _empty_room(setpoint: float = 24.0) -> pd.DataFrame:
    index = _index("2026-09-06 00:00", 12)
    return pd.DataFrame({"occ": 0.0, "setpoint": setpoint, "dehum": 0.0}, index=index)


DAY = ("2026-09-06 00:00", "2026-09-07 00:00")


def test_unrented_room_left_at_a_guest_set_point_fires_after_twenty_minutes() -> None:
    frame = _empty_room()
    (episode,) = _episodes("guest_room_unrented_setback", frame, used=[_use("vacant", *DAY)])
    assert episode.start == frame.index[0] + pd.Timedelta(minutes=20)
    assert episode.excess > 2.5
    assert len(_episodes("guest_room_unrented_setback", frame, used=[_use("out_of_order", *DAY)])) == 1


def test_unrented_room_quiet_when_reset_dehumidifying_rented_or_unknown() -> None:
    assert _episodes("guest_room_unrented_setback", _empty_room(27.0), used=[_use("vacant", *DAY)]) == []
    dehumidifying = _empty_room().assign(dehum=1.0)
    assert _episodes("guest_room_unrented_setback", dehumidifying, used=[_use("vacant", *DAY)]) == []
    assert _episodes("guest_room_unrented_setback", _empty_room(), used=[_use("rented", *DAY)]) == []
    # a room the property-management system says nothing about is never judged as vacant
    assert _episodes("guest_room_unrented_setback", _empty_room(), used=[]) == []


def test_unrented_room_may_return_an_hour_before_a_scheduled_arrival() -> None:
    frame = _empty_room()
    used = [
        _use("vacant", "2026-09-06 00:00", "2026-09-06 08:00"),
        _use("arrival", "2026-09-06 08:00", DAY[1]),
    ]
    episodes = _episodes("guest_room_unrented_setback", frame, used=used)
    assert episodes and max(e.end for e in episodes) < _at(frame.index, "07:00")


# --- H2: rented rooms rise 4 F within 20 minutes of the guest leaving --------------------------


def _stay(after: float, *, leaves: str = "08:00") -> pd.DataFrame:
    frame = pd.DataFrame({"occ": 1.0, "setpoint": 22.0, "dehum": 0.0}, index=_index("2026-08-10 00:00", 14))
    out = frame.index >= _at(frame.index, leaves)
    frame.loc[out, "occ"] = 0.0
    frame.loc[frame.index >= _at(frame.index, leaves) + TEN, "setpoint"] = after
    return frame


RENTED = [_use("rented", "2026-08-09 14:00", "2026-08-12 12:00")]


def test_rented_room_that_keeps_the_guest_set_point_fires() -> None:
    frame = _stay(after=22.0)
    (episode,) = _episodes("guest_room_rented_setback", frame, used=RENTED)
    assert episode.start == _at(frame.index, "08:20")
    (small,) = _episodes("guest_room_rented_setback", _stay(after=23.0), used=RENTED)
    assert 1.0 < small.excess < 1.2


def test_rented_room_quiet_when_it_sets_back_or_the_guest_never_came_in() -> None:
    assert _episodes("guest_room_rented_setback", _stay(after=24.5), used=RENTED) == []
    never_in = _stay(after=22.0).assign(occ=0.0)
    assert _episodes("guest_room_rented_setback", never_in, used=RENTED) == []
    assert (
        _episodes(
            "guest_room_rented_setback",
            _stay(after=22.0),
            used=[_use("vacant", "2026-08-09 14:00", "2026-08-12 12:00")],
        )
        == []
    )


def test_rented_room_quiet_while_dehumidifying() -> None:
    assert _episodes("guest_room_rented_setback", _stay(after=22.0).assign(dehum=1.0), used=RENTED) == []


# --- H7: humidity guard (a safety floor) --------------------------------------------------------


def test_humidity_guard_fires_after_four_hours_and_is_a_safety_floor() -> None:
    (rule,) = rules_for(["guest_room_humidity_high"])
    assert rule.safety_floor
    index = _index("2026-09-10 00:00", 12)
    humid = pd.DataFrame({"rh": np.where(index < _at(index, "05:00"), 0.70, 0.55)}, index=index)
    assert len(_episodes("guest_room_humidity_high", humid)) == 1
    short = pd.DataFrame({"rh": np.where(index < _at(index, "03:00"), 0.70, 0.55)}, index=index)
    assert _episodes("guest_room_humidity_high", short) == []
    assert _episodes("guest_room_humidity_high", pd.DataFrame({"rh": 0.62}, index=index)) == []


# --- H8: balcony door open while the fan coil cools ---------------------------------------------


def _door(open_from: str, open_until: str, valve: float) -> pd.DataFrame:
    index = _index("2026-08-20 08:00", 8)
    door = (index >= _at(index, open_from)) & (index < _at(index, open_until))
    return pd.DataFrame({"door": door.astype(float), "valve": valve}, index=index)


def test_door_open_through_whole_hours_while_cooling_fires() -> None:
    assert len(_episodes("guest_room_door_open_cooling", _door("10:00", "13:00", 0.5))) == 1


def test_door_quiet_when_the_interlock_works_or_the_door_closes_within_the_hour() -> None:
    assert _episodes("guest_room_door_open_cooling", _door("10:00", "13:00", 0.0)) == []
    assert _episodes("guest_room_door_open_cooling", _door("10:00", "10:50", 0.5)) == []


# --- H3: a function-room AHU cooling between bookings -------------------------------------------


def _ballroom(start: str = "08:00") -> pd.DataFrame:
    index = _index("2026-05-03 00:00", 72)
    local_hour = index.hour + index.minute / 60
    running = local_hour >= pd.Timestamp(f"2026-05-03 {start}").hour
    return pd.DataFrame({"fan": running.astype(float), "ccv_cmd": np.where(running, 0.5, 0.0)}, index=index)


KNOWN = {"known_from": "2026-05-03T00:00:00", "known_until": "2026-05-05T00:00:00", "tz": TZ}
BOOKED = [_use("booked", "2026-05-04 18:00", "2026-05-04 23:00", "BALL")]


def test_function_room_unit_cooling_unbooked_days_fires() -> None:
    episodes = _episodes("function_space_unbooked_cooling", _ballroom(), KNOWN, used=BOOKED)
    days = {e.start.date().isoformat() for e in episodes}
    assert days == {"2026-05-03", "2026-05-04", "2026-05-05"}


def test_function_room_unit_quiet_within_its_booking_allowance_or_outside_the_calendar() -> None:
    frame = _ballroom()
    frame.loc[:, ["fan", "ccv_cmd"]] = 0.0
    window = (frame.index >= pd.Timestamp("2026-05-04 16:00", tz=TZ)) & (
        frame.index < pd.Timestamp("2026-05-05 00:00", tz=TZ)
    )
    frame.loc[window, "fan"] = 1.0
    frame.loc[window, "ccv_cmd"] = 0.5
    assert _episodes("function_space_unbooked_cooling", frame, KNOWN, used=BOOKED) == []
    assert _episodes("function_space_unbooked_cooling", _ballroom(), {"tz": TZ}, used=BOOKED) == []


# --- H4 and H5: plant units judged against their own development period ------------------------


def _ahu(*, development_heating: float, later_heating: float) -> pd.DataFrame:
    index = _index("2024-01-01 00:00", 24 * 80, HOUR)
    late = index >= index[0] + pd.Timedelta(days=CONFIG.learned.development_days)
    heating = np.where(late, later_heating, development_heating)
    return pd.DataFrame({"fan": 1.0, "ccv_cmd": 0.5, "hcv_cmd": heating}, index=index)


def test_heating_and_cooling_together_fires_after_the_development_period() -> None:
    episodes = _episodes(
        "ahu_simultaneous_heating_cooling", _ahu(development_heating=0.0, later_heating=0.35), step=HOUR
    )
    assert len(episodes) == 1
    assert episodes[0].start == pd.Timestamp("2024-02-26 00:00", tz=TZ)


def test_heating_and_cooling_quiet_on_a_clean_unit_or_one_that_reheats_by_design() -> None:
    clean = _ahu(development_heating=0.0, later_heating=0.0)
    assert _episodes("ahu_simultaneous_heating_cooling", clean, step=HOUR) == []
    pool = _ahu(development_heating=0.35, later_heating=0.35)
    assert _episodes("ahu_simultaneous_heating_cooling", pool, step=HOUR) == []
    flagged = _ahu(development_heating=0.0, later_heating=0.35)
    assert _episodes("ahu_simultaneous_heating_cooling", flagged, {"reheat_by_design": True}, step=HOUR) == []


def _mau(*, later_night: float, development_night: float = 0.4) -> pd.DataFrame:
    index = _index("2024-01-01 00:00", 24 * 70, HOUR)
    night = (index.hour >= 22) | (index.hour < 6)
    late = index >= index[0] + pd.Timedelta(days=CONFIG.learned.development_days)
    speed = np.where(night, np.where(late, later_night, development_night), 1.0)
    return pd.DataFrame({"fan_speed": speed}, index=index)


def test_fresh_air_unit_that_lost_its_night_reduction_fires() -> None:
    episodes = _episodes("mau_reduction_lost", _mau(later_night=1.0), {"tz": TZ}, step=HOUR)
    assert len(episodes) >= 10
    assert all(e.start.hour in (22, 23, 0, 1, 2, 3, 4, 5) for e in episodes)


def test_fresh_air_unit_quiet_when_it_keeps_its_reduction_or_never_had_one() -> None:
    assert _episodes("mau_reduction_lost", _mau(later_night=0.4), {"tz": TZ}, step=HOUR) == []
    flat = _mau(later_night=1.0, development_night=1.0)
    assert _episodes("mau_reduction_lost", flat, {"tz": TZ}, step=HOUR) == []


# --- The contract ---------------------------------------------------------------------------


def test_each_room_rule_names_the_expected_use_states_it_binds_to() -> None:
    states = {
        rule.id: rule.expected_use
        for rule in rules_for(
            ["guest_room_unrented_setback", "guest_room_rented_setback", "function_space_unbooked_cooling"]
        )
    }
    assert states == {
        "guest_room_unrented_setback": frozenset({"vacant", "out_of_order"}),
        "guest_room_rented_setback": frozenset({"rented"}),
        "function_space_unbooked_cooling": frozenset({"booked"}),
    }
