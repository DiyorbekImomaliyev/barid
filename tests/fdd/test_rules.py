"""Every rule fires on its planted fault and stays quiet on healthy telemetry."""

from __future__ import annotations

from collections.abc import Callable, Mapping

import numpy as np
import pandas as pd
import pytest

from barid.fdd.config import FddConfig
from barid.fdd.episodes import Episode, find_episodes
from barid.fdd.rules import REGISTRY, RuleInput, rules_for
from barid.schema import Label

Frame = Callable[..., pd.DataFrame]
CONFIG = FddConfig()


def _episodes(rule_id: str, frame: pd.DataFrame, params: Mapping[str, object] | None = None) -> list[Episode]:
    (rule,) = rules_for([rule_id])
    step = pd.Timedelta(minutes=1)
    roles = frame[[c for c in rule.roles if c in frame.columns]]
    verdict = rule.condition(RuleInput(roles, params or {}, CONFIG, step))
    assert verdict.evaluable.dtype == bool
    return find_episodes(verdict.condition, verdict.excess, step, CONFIG.apar.persistence_min)


def _after(frame: pd.DataFrame, hours: float = 1.0) -> pd.Series:
    """Mask selecting everything after the first ``hours`` of the frame."""
    return pd.Series(frame.index >= frame.index[0] + pd.Timedelta(hours=hours), index=frame.index)


AHU_RULES = [r.id for r in REGISTRY if r.equipment is Label.AHU and not r.id.startswith("ahu_cooling_on")]


@pytest.mark.parametrize("rule_id", AHU_RULES)
def test_ahu_rules_are_silent_on_a_healthy_unit(rule_id: str, frame_factory: Frame) -> None:
    assert _episodes(rule_id, frame_factory()) == []


def test_r19_supply_air_warm_with_valve_saturated(frame_factory: Frame) -> None:
    frame = frame_factory()
    late = _after(frame)
    frame.loc[late, "ccv_cmd"] = 1.0
    frame.loc[late, "sat"] = frame["sat_sp"] + 3.0
    (episode,) = _episodes("ahu_sat_high_cooling_saturated", frame)
    assert episode.excess == pytest.approx(1.0)


def test_r1_r7_supply_air_below_mixed_air_with_valve_closed(frame_factory: Frame) -> None:
    frame = frame_factory().assign(ccv_cmd=0.0)
    frame["sat"] = frame["mat"] + 1.1
    assert _episodes("ahu_sat_below_mat_valve_closed", frame) == []
    frame["sat"] = frame["mat"] - 2.0
    assert len(_episodes("ahu_sat_below_mat_valve_closed", frame)) == 1


def test_r7_supply_air_above_mixed_air_in_free_cooling(frame_factory: Frame) -> None:
    frame = frame_factory().assign(ccv_cmd=0.0, oad_cmd=0.5)
    frame["sat"] = frame["mat"] + 4.0
    assert len(_episodes("ahu_sat_above_mat_coil_off", frame)) == 1


def test_r18_outdoor_air_fraction_far_from_minimum(frame_factory: Frame) -> None:
    frame = frame_factory()
    frame["mat"] = frame["rat"] + 0.7 * (frame["oat"] - frame["rat"])
    (episode,) = _episodes("ahu_oa_fraction_off_minimum", frame, {"min_oa_fraction": 0.15})
    assert episode.excess == pytest.approx(0.25)


def test_r18_needs_a_meaningful_temperature_spread(frame_factory: Frame) -> None:
    frame = frame_factory().assign(oat=26.0)
    frame["mat"] = frame["rat"] + 0.7 * (frame["oat"] - frame["rat"])
    assert _episodes("ahu_oa_fraction_off_minimum", frame) == []


def test_r10_mixed_air_differs_from_outdoor_air_at_full_economiser(frame_factory: Frame) -> None:
    frame = frame_factory().assign(oad_cmd=1.0)
    frame["mat"] = frame["rat"] + 0.75 * (frame["oat"] - frame["rat"])
    assert len(_episodes("ahu_mat_not_oat_full_economizer", frame)) == 1


def test_r26_r27_mixed_air_outside_its_sources(frame_factory: Frame) -> None:
    frame = frame_factory().assign(mat=40.0)
    assert len(_episodes("ahu_mat_outside_oa_ra_range", frame)) == 1


def test_fan_running_while_unoccupied(frame_factory: Frame) -> None:
    frame = frame_factory().assign(occ=0.0)
    assert len(_episodes("ahu_fan_on_unoccupied", frame)) == 1


def test_valve_leak_and_stuck_valve_feedback(frame_factory: Frame) -> None:
    leaking = frame_factory().assign(ccv_cmd=0.0, ccv_pos=0.1)
    assert len(_episodes("ahu_cooling_valve_not_closing", leaking)) == 1
    assert _episodes("ahu_cooling_valve_not_tracking", leaking) == []
    stuck = frame_factory().assign(ccv_cmd=1.0, ccv_pos=0.5)
    assert len(_episodes("ahu_cooling_valve_not_tracking", stuck)) == 1
    assert _episodes("ahu_cooling_valve_not_closing", stuck) == []


def test_outdoor_damper_feedback(frame_factory: Frame) -> None:
    frame = frame_factory().assign(oad_pos=0.75)
    assert len(_episodes("ahu_oa_damper_feedback_mismatch", frame)) == 1


def test_zone_too_cold_uses_the_lower_setpoint(frame_factory: Frame) -> None:
    frame = frame_factory().rename(columns={"z1_temp": "zone_temp"})
    assert _episodes("zone_too_cold", frame, {"setpoint_c": 23.0}) == []
    frame["zone_temp"] = 20.0
    assert len(_episodes("zone_too_cold", frame, {"setpoint_c": 23.0})) == 1
    assert _episodes("zone_too_cold", frame, {"setpoint_c": 23.0, "heating_setpoint_c": 21.5}) == []
    assert _episodes("zone_too_cold", frame) == []


def test_vav_damper_feedback(frame_factory: Frame) -> None:
    frame = frame_factory().rename(columns={"v1_cmd": "damper_cmd", "v1_pos": "damper_pos"})
    assert _episodes("vav_damper_feedback_mismatch", frame) == []
    frame["damper_pos"] = 0.9
    assert len(_episodes("vav_damper_feedback_mismatch", frame)) == 1


def test_ets_low_delta_t_only_under_load(frame_factory: Frame) -> None:
    frame = frame_factory().rename(columns={"chws": "chws_temp", "chwr": "chwr_temp"})
    assert _episodes("ets_low_delta_t", frame, {"design_delta_t": 8.0}) == []
    frame["chwr_temp"] = frame["chws_temp"] + 4.0
    assert len(_episodes("ets_low_delta_t", frame, {"design_delta_t": 8.0})) == 1
    assert len(_episodes("ets_low_delta_t", frame.drop(columns="chw_flow"))) == 1
    frame["chw_flow"] = np.where(_after(frame, hours=0.5), 0.0, 40.0)
    assert _episodes("ets_low_delta_t", frame) == []


def test_overcooling_of_unscheduled_zone(frame_factory: Frame) -> None:
    frame = frame_factory().rename(columns={"z1_temp": "zone_temp"}).assign(zone_temp=21.5)
    params: dict[str, object] = {"setpoint_c": 23.0, "tz": "Asia/Qatar", "slots": []}
    assert len(_episodes("zone_overcooled_unscheduled", frame, params)) == 1
    params["slots"] = [{"dow": 1, "start_min": 0, "end_min": 24 * 60}]
    assert _episodes("zone_overcooled_unscheduled", frame, params) == []
    at_setpoint = frame.assign(zone_temp=22.5)
    assert _episodes("zone_overcooled_unscheduled", at_setpoint, {"setpoint_c": 23.0}) == []
    idle = frame.assign(fan=0.0)
    assert _episodes("zone_overcooled_unscheduled", idle, {"setpoint_c": 23.0}) == []


def test_cooling_on_weekend_respects_classes_and_holidays(frame_factory: Frame) -> None:
    friday = frame_factory(start="2026-01-09 06:00")
    assert len(_episodes("ahu_cooling_on_weekend", friday, {"tz": "Asia/Qatar"})) == 1
    weekend_class = {"slots": [{"dow": 5, "start_min": 0, "end_min": 24 * 60}]}
    assert _episodes("ahu_cooling_on_weekend", friday, weekend_class) == []
    assert _episodes("ahu_cooling_on_weekend", friday, {"weekend_dows": [6, 7]}) == []
    monday = frame_factory()
    assert _episodes("ahu_cooling_on_weekend", monday) == []
    holiday = {"closures": [{"start": "2026-01-05T00:00:00+03:00", "end": "2026-01-06T00:00:00+03:00"}]}
    assert len(_episodes("ahu_cooling_on_weekend", monday, holiday)) == 1
    idle = friday.assign(ccv_cmd=0.0)
    assert _episodes("ahu_cooling_on_weekend", idle) == []


def test_cooling_outside_ramadan_hours(frame_factory: Frame) -> None:
    ramadan = [
        {"start": "2026-02-18T00:00:00+03:00", "end": "2026-03-20T00:00:00+03:00", "work_start_min": None},
    ]
    in_ramadan = frame_factory(start="2026-02-23 06:00")
    episodes = _episodes("ahu_cooling_ramadan_offhours", in_ramadan, {"ramadan": ramadan})
    assert [e.start.hour for e in episodes] == [6, 14]
    assert _episodes("ahu_cooling_ramadan_offhours", in_ramadan) == []
    friday = frame_factory(start="2026-02-20 06:00")
    assert _episodes("ahu_cooling_ramadan_offhours", friday, {"ramadan": ramadan}) == []


def test_registry_is_consistent() -> None:
    ids = [r.id for r in REGISTRY]
    assert len(ids) == len(set(ids)) >= 10
    for rule in REGISTRY:
        assert set(rule.required).isdisjoint(rule.optional), rule.id
        assert rule.scale > 0 and rule.causes and rule.symptom, rule.id
    assert rules_for(["zone_too_cold"])[0].id == "zone_too_cold"
    with pytest.raises(KeyError, match="nope"):
        rules_for(["nope"])
