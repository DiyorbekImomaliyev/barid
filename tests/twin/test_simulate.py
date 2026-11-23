"""Physics and planted faults of the campus simulation (synthetic weather)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from barid.twin.era5 import Weather
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import SimulationResult, plant_cop, simulate, window_hours


def _window(result: SimulationResult, scenario_id: str) -> np.ndarray:
    s = result.campus.scenario(scenario_id)
    return window_hours(result, s.start, s.end)


def test_streams_cover_every_hour_and_are_finite(result: SimulationResult) -> None:
    assert len(result.index) == 731 * 24
    for stream, values in result.streams.items():
        assert values.shape == (len(result.index),), stream
        assert np.isfinite(values).all(), stream
    assert set(result.stream_info) == set(result.streams)


def test_meters_are_non_negative_and_plant_covers_the_campus(result: SimulationResult) -> None:
    for stream, info in result.stream_info.items():
        if info.kind in {"chilledwater", "electricity"}:
            assert result.streams[stream].min() >= 0.0, stream
    act = result.actual
    total = act.building_chw_w.sum()
    assert act.plant_chw_w.sum() == pytest.approx(total * 1.03, rel=0.01)  # network gains, storage losses


def test_conditioned_zones_hold_their_setpoint(result: SimulationResult) -> None:
    on = result.actual.controls.on
    error = np.abs(result.actual.zone_temp - result.actual.controls.setpoint)[on]
    assert np.median(error) < 0.5


def test_simulation_is_deterministic(
    campus: CampusScenario, weather: Weather, result: SimulationResult
) -> None:
    again = simulate(campus, weather, counterfactuals=False)
    for stream in ("LH-M-CHW", "LIB-AHU-2.SAT", "ETS-ADM.CHWR_T"):
        np.testing.assert_array_equal(again.streams[stream], result.streams[stream])


def test_wrong_weather_index_is_rejected(campus: CampusScenario, weather: Weather) -> None:
    short = type(weather)(**{k: v[:-1] for k, v in vars(weather).items()})
    with pytest.raises(ValueError, match="every local hour"):
        simulate(campus, short, counterfactuals=False)


def test_counterfactual_matches_before_the_fault_starts(result: SimulationResult) -> None:
    for scenario in result.campus.scenarios:
        before = result.index.date < scenario.start
        alt = result.counterfactuals[scenario.id]
        np.testing.assert_array_equal(result.actual.building_chw_w[before], alt.building_chw_w[before])


def test_s1_overcools_the_unscheduled_classrooms(result: SimulationResult) -> None:
    mask = _window(result, "S1")
    z = result.layout.zone_index("LH-L1-Z3")
    on = result.actual.controls.on[:, z]
    assert result.actual.zone_temp[mask & on, z].mean() < 22.0
    b = result.layout.building_ids.index("QA-DOH-LH")
    alt = result.counterfactuals["S1"]
    assert result.actual.building_chw_w[mask, b].sum() > alt.building_chw_w[mask, b].sum()


def test_s2_supply_air_rises_with_the_valve_saturated(result: SimulationResult) -> None:
    mask = _window(result, "S2")
    fan = result.streams["LIB-AHU-2.FAN_STATUS"] > 0.5
    excess = result.streams["LIB-AHU-2.SAT"] - result.streams["LIB-AHU-2.SAT_SP"]
    assert excess[mask & fan].mean() > excess[~mask & fan].mean() + 0.3
    assert (result.streams["LIB-AHU-2.CHW_VLV"][mask & fan] >= 95).mean() > 0.05


def test_s3_runs_the_lab_ahu_on_weekends(result: SimulationResult) -> None:
    weekend = np.isin(result.index.day_of_week, [4, 5])
    fan = result.streams["ENG-AHU-1.FAN_STATUS"] > 0.5
    mask = _window(result, "S3")
    assert fan[mask & weekend].sum() > 100
    assert fan[~mask & weekend].sum() == 0


def test_s4_lowers_the_delta_t_at_ets_adm(result: SimulationResult) -> None:
    mask = _window(result, "S4")
    b = result.layout.building_ids.index("QA-DOH-ADM")
    loaded = result.actual.building_chw_w[:, b] > 0.25 * result.sizing.building_design_w[b]
    delta = result.streams["ETS-ADM.CHWR_T"] - result.streams["ETS-ADM.CHWS_T"]
    assert np.median(delta[mask & loaded]) < 0.6 * np.median(delta[~mask & loaded])


def test_s5_keeps_normal_hours_in_ramadan(result: SimulationResult) -> None:
    mask = _window(result, "S5")
    early = np.asarray(result.index.hour == 7) & ~np.isin(result.index.day_of_week, [4, 5])
    fan = result.streams["ADM-AHU-1.FAN_STATUS"] > 0.5
    assert fan[mask & early].sum() > 10
    ramadan_2024 = (result.index.date >= dt.date(2024, 3, 11)) & (result.index.date <= dt.date(2024, 4, 9))
    assert fan[ramadan_2024 & early].sum() == 0


def test_i1_saves_chilled_water_against_the_fault_carrying_on(result: SimulationResult) -> None:
    fix = result.campus.interventions[0]
    after = result.index.date >= fix.date
    b = result.layout.building_ids.index(fix.building)
    alt = result.counterfactuals[fix.id]
    saved = alt.building_chw_w[after, b].sum() - result.actual.building_chw_w[after, b].sum()
    assert saved > 0.05 * alt.building_chw_w[after, b].sum()


def test_plant_cop_falls_with_wet_bulb_and_part_load() -> None:
    wet = plant_cop(np.array([20.0, 28.0]), np.array([0.7, 0.7]))
    assert wet[0] > wet[1]
    part = plant_cop(np.array([24.0, 24.0]), np.array([0.7, 0.2]))
    assert part[0] > part[1]
    assert plant_cop(np.array([40.0]), np.array([0.0]))[0] >= 2.5
