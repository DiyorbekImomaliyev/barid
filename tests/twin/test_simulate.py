"""Physics and planted faults of the campus simulation (synthetic weather)."""

from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any

import numpy as np
import pytest

from barid.twin.era5 import Weather
from barid.twin.occupancy import draw_blocks
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import SimulationResult, plant_cop, simulate, window_hours
from barid.twin.timetable import day_calendar

SNAPSHOT = dt.date(2025, 12, 31)


def _window(result: SimulationResult, scenario_id: str) -> np.ndarray:
    s = result.campus.scenario(scenario_id)
    return window_hours(result, s.start, s.end)


def test_streams_cover_every_hour_and_are_finite(result: SimulationResult) -> None:
    assert len(result.index) == 1035 * 24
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


def _assert_same_arrays(left: Any, right: Any, where: str) -> None:
    """Every array field of two dataclasses (nested ones included) is bit-identical."""
    for f in dataclasses.fields(left):
        a, b = getattr(left, f.name), getattr(right, f.name)
        if dataclasses.is_dataclass(a):
            _assert_same_arrays(a, b, f"{where}.{f.name}")
        elif isinstance(a, np.ndarray):
            np.testing.assert_array_equal(a, b, err_msg=f"{where}.{f.name}")


@pytest.fixture(scope="module")
def snapshot_run(campus: CampusScenario, weather: Weather) -> SimulationResult:
    """The campus simulated as if its period had ended on 2025-12-31."""
    return simulate(campus.until(SNAPSHOT), weather.until(SNAPSHOT))


def test_full_run_cut_at_2025_equals_a_run_that_ended_there(
    result: SimulationResult, snapshot_run: SimulationResult
) -> None:
    """The 2025 store is the truncation of the full-horizon run, stream by stream.

    Sizing over the fixed design period, separate random generators for later years and a
    causal hourly loop make every 2024-2025 value independent of how far the run goes on.
    """
    cut = result.until(SNAPSHOT)
    assert cut.index.equals(snapshot_run.index) and len(cut.index) == 731 * 24
    assert cut.campus == snapshot_run.campus and cut.days == snapshot_run.days
    _assert_same_arrays(cut.sizing, snapshot_run.sizing, "sizing")
    _assert_same_arrays(cut.weather, snapshot_run.weather, "weather")
    _assert_same_arrays(cut.actual, snapshot_run.actual, "actual")
    assert (
        cut.counterfactuals.keys()
        == snapshot_run.counterfactuals.keys()
        == {"S1", "S2", "S3", "S4", "S5", "I1"}
    )
    for key, alternative in snapshot_run.counterfactuals.items():
        _assert_same_arrays(cut.counterfactuals[key], alternative, key)
    assert cut.streams.keys() == snapshot_run.streams.keys()
    for stream, values in snapshot_run.streams.items():
        np.testing.assert_array_equal(cut.streams[stream], values, err_msg=stream)
    assert cut.stream_info == snapshot_run.stream_info


def test_each_later_year_draws_from_its_own_generator(campus: CampusScenario) -> None:
    days = tuple(day_calendar(campus))
    rng = np.random.default_rng(campus.seed)
    blocks = draw_blocks(campus, days, rng)
    assert blocks[0][1] is rng
    covered = np.concatenate([selection for selection, _ in blocks])
    np.testing.assert_array_equal(np.sort(covered), np.arange(len(days)))
    assert days[blocks[0][0][-1]].day == campus.design_end
    ((later, generator),) = blocks[1:]
    assert {days[i].day.year for i in later} == {2026}
    expected = np.random.default_rng([campus.seed, 2026]).random(3)
    np.testing.assert_array_equal(generator.random(3), expected)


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


def test_i2_holds_empty_zones_at_the_setback_and_keeps_occupied_ones_comfortable(
    result: SimulationResult,
) -> None:
    """On break days after I2 the AHUs keep their hours; only zones nobody uses that day set back."""
    fix = result.campus.interventions[1]
    alt = result.counterfactuals[fix.id]
    layout, act = result.layout, result.actual
    breaks = np.array([d.day_type == "break" and d.day >= fix.date for d in result.days])
    hours = np.repeat(breaks, 24)
    np.testing.assert_array_equal(act.controls.on, alt.controls.on)
    on = act.controls.on
    for zone in ("LH-L0-Z3", "LH-L1-Z6"):  # the lobbies have visitors on break days
        z = layout.zone_index(zone)
        assert (act.controls.setpoint[hours & on[:, z], z] == result.campus.setpoints.occupied_c).all()
    for zone in ("LH-L0-Z1", "LH-L1-Z1"):  # an auditorium and a classroom zone, empty on break days
        z = layout.zone_index(zone)
        held = hours & on[:, z]
        assert held.sum() > 0
        assert (act.controls.setpoint[held, z] == result.campus.setpoints.unoccupied_c).all()
        temp = act.zone_temp[:, z]
        warm = held[1:] & held[:-1] & (temp[:-1] > result.campus.setpoints.unoccupied_c + 0.1)
        assert warm.sum() > 0 and (temp[1:][warm] < temp[:-1][warm]).all()  # cooled, never floating
    b = layout.building_ids.index(fix.building)
    assert alt.building_chw_w[hours, b].sum() > act.building_chw_w[hours, b].sum()


def test_plant_cop_falls_with_wet_bulb_and_part_load() -> None:
    wet = plant_cop(np.array([20.0, 28.0]), np.array([0.7, 0.7]))
    assert wet[0] > wet[1]
    part = plant_cop(np.array([24.0, 24.0]), np.array([0.7, 0.2]))
    assert part[0] > part[1]
    assert plant_cop(np.array([40.0]), np.array([0.0]))[0] >= 2.5
