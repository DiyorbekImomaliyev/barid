"""Weather-swap placebos: deterministic, weather the only difference, zero truth, complete units.

The short runs use a six-day calendar that crosses 29 February of a leap weather year, on
synthetic weather, so they need no data; the data-marked test checks the real ERA5 years.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import fields, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.paths import repo_root
from barid.twin.era5 import Weather, load_weather, weather_from_frame
from barid.twin.hotel.scenario import HotelScenario, load_hotel_scenario
from barid.twin.hotel.simulate import HotelSizing, simulate_hotel
from barid.twin.outputs import write_weather
from barid.twin.placebo import (
    ERA5_YEAR_FILES,
    UNITS_FILE,
    PlaceboBuild,
    PlaceboTwin,
    build_placebos,
    calendar_index,
    campus_on_calendar,
    campus_sizing,
    campus_twin,
    hotel_on_calendar,
    hotel_sizing,
    hotel_twin,
    on_calendar,
    placebo_markdown,
    placebo_report,
)
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import Controls, SimulationResult, Sizing, ahu_meter_id, simulate

TZ = "Asia/Qatar"
START, END = dt.date(2025, 2, 26), dt.date(2025, 3, 3)
YEARS = (2019, 2020, 2021)
"""2020 is a leap year: its 29 February has no calendar day."""
SIZING_YEAR = 2025


def synthetic_years(years: Sequence[int]) -> Weather:
    """Hot-humid hours on START..END of each year (29 February included); later years run warmer."""
    parts = [calendar_index(START.replace(year=y), END.replace(year=y), TZ) for y in years]
    index = pd.DatetimeIndex(parts[0].append(parts[1:]))
    hour = index.hour.to_numpy(dtype=float)
    warmer = (index.year.to_numpy(dtype=float) - 2019.0) * 0.8
    t_out = 30.0 + warmer + 6.0 * np.sin(2 * np.pi * (hour - 9) / 24) + 0.5 * index.day.to_numpy()
    t_dew = 18.0 + 0.5 * warmer + 0.2 * index.day.to_numpy(dtype=float)
    ghi = np.clip(900.0 * np.sin(np.pi * (hour - 5.5) / 13.0), 0.0, None)
    return weather_from_frame(index, t_out, t_dew, ghi, np.full(len(index), 100_800.0))


@pytest.fixture(scope="module")
def years_weather() -> Weather:
    return synthetic_years((*YEARS, SIZING_YEAR))


@pytest.fixture(scope="module")
def calendar() -> pd.DatetimeIndex:
    return calendar_index(START, END, TZ)


@pytest.fixture(scope="module")
def hotel() -> HotelScenario:
    return load_hotel_scenario()


@pytest.fixture(scope="module")
def sizing(campus: CampusScenario, years_weather: Weather, calendar: pd.DatetimeIndex) -> Sizing:
    return campus_sizing(
        campus_on_calendar(campus, START, END), on_calendar(years_weather, SIZING_YEAR, calendar)
    )


@pytest.fixture(scope="module")
def hotel_equipment(hotel: HotelScenario, years_weather: Weather, calendar: pd.DatetimeIndex) -> HotelSizing:
    return hotel_sizing(
        hotel_on_calendar(hotel, START, END), on_calendar(years_weather, SIZING_YEAR, calendar)
    )


@pytest.fixture(scope="module")
def twins(
    campus: CampusScenario, hotel: HotelScenario, sizing: Sizing, hotel_equipment: HotelSizing
) -> tuple[PlaceboTwin, ...]:
    return (campus_twin(campus, sizing, START, END), hotel_twin(hotel, hotel_equipment, START, END))


def _build(twins: Sequence[PlaceboTwin], weather: Weather, out_dir: Path) -> PlaceboBuild:
    return build_placebos(twins, weather, YEARS, start=START, end=END, out_dir=out_dir)


@pytest.fixture(scope="module")
def out_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("placebo")


@pytest.fixture(scope="module")
def build(twins: tuple[PlaceboTwin, ...], years_weather: Weather, out_dir: Path) -> PlaceboBuild:
    return _build(twins, years_weather, out_dir)


@pytest.fixture(scope="module")
def units(build: PlaceboBuild, out_dir: Path) -> pd.DataFrame:
    """The units table as a reader sees it, read back from disk."""
    assert UNITS_FILE in build.files
    return pd.read_csv(out_dir / UNITS_FILE)


# --------------------------------------------------------------------------- weather years


def test_a_weather_year_lands_on_the_calendar_by_date_without_29_february(
    years_weather: Weather, calendar: pd.DatetimeIndex
) -> None:
    mapped = on_calendar(years_weather, 2020, calendar)
    source = years_weather.index
    kept = (source.year == 2020) & ~((source.month == 2) & (source.day == 29))
    assert mapped.index.equals(calendar)
    for f in fields(mapped):
        if f.name != "index":
            assert np.array_equal(getattr(mapped, f.name), getattr(years_weather, f.name)[kept]), f.name
    march = (calendar.month == 3) & (calendar.day == 1)
    first_march = (source.year == 2020) & (source.month == 3) & (source.day == 1)
    assert np.array_equal(mapped.t_out[march], years_weather.t_out[first_march])


def test_a_weather_year_missing_hours_is_refused(years_weather: Weather, calendar: pd.DatetimeIndex) -> None:
    with pytest.raises(ValueError, match="lacks"):
        on_calendar(years_weather, 2018, calendar)


# --------------------------------------------------------------------------- the twin under two weathers


def _campus_run(campus: CampusScenario, sizing: Sizing, weather: Weather) -> SimulationResult:
    return simulate(campus_on_calendar(campus, START, END), weather, counterfactuals=False, sizing=sizing)


def test_the_campus_years_differ_only_by_weather(
    campus: CampusScenario, sizing: Sizing, years_weather: Weather, calendar: pd.DatetimeIndex
) -> None:
    fit, predict = (_campus_run(campus, sizing, on_calendar(years_weather, y, calendar)) for y in YEARS[:2])
    assert fit.days == predict.days and fit.courses == predict.courses
    assert fit.sizing is predict.sizing is sizing
    for f in fields(Controls):
        assert np.array_equal(getattr(fit.actual.controls, f.name), getattr(predict.actual.controls, f.name))
    assert not np.array_equal(fit.weather.t_out, predict.weather.t_out)
    assert not np.array_equal(fit.actual.building_chw_w, predict.actual.building_chw_w)


def test_no_fault_and_no_fix_acts_in_any_placebo_year(
    campus: CampusScenario,
    hotel: HotelScenario,
    sizing: Sizing,
    years_weather: Weather,
    calendar: pd.DatetimeIndex,
) -> None:
    placebo = campus_on_calendar(campus, START, END)
    assert placebo.scenarios == () and placebo.interventions == ()
    hotel_placebo = hotel_on_calendar(hotel, START, END)
    assert hotel_placebo.scenarios == () and hotel_placebo.interventions == ()
    for year in YEARS:
        controls = _campus_run(campus, sizing, on_calendar(years_weather, year, calendar)).actual.controls
        assert (controls.capacity_factor == 1.0).all() and (controls.dt_factor == 1.0).all()


def test_the_hotel_years_differ_only_by_weather(
    hotel: HotelScenario, hotel_equipment: HotelSizing, years_weather: Weather, calendar: pd.DatetimeIndex
) -> None:
    placebo = hotel_on_calendar(hotel, START, END)
    fit, predict = (
        simulate_hotel(
            placebo, on_calendar(years_weather, y, calendar), counterfactuals=False, sizing=hotel_equipment
        )
        for y in YEARS[:2]
    )
    assert fit.occupants == predict.occupants and fit.bookings == predict.bookings
    assert np.array_equal(fit.actual.on, predict.actual.on)
    assert np.array_equal(fit.actual.setpoint, predict.actual.setpoint)
    assert not np.array_equal(fit.actual.meters.building_chw_w, predict.actual.meters.building_chw_w)


def test_the_same_weather_gives_the_same_meters(
    twins: tuple[PlaceboTwin, ...], years_weather: Weather, calendar: pd.DatetimeIndex
) -> None:
    weather = on_calendar(years_weather, YEARS[0], calendar)
    for twin in twins:
        first, second = twin.read(weather), twin.read(weather)
        assert first.keys() == second.keys()
        assert all(np.array_equal(first[m], second[m]) for m in first)


# --------------------------------------------------------------------------- the build


def test_a_short_build_is_byte_identical(build: PlaceboBuild, years_weather: Weather, tmp_path: Path) -> None:
    again = _build(build.twins, years_weather, tmp_path)
    assert again.files == build.files
    assert again.digest == build.digest
    assert len(build.files) == len(YEARS) * 3 + 1


def test_every_unit_carries_its_zero_truth(
    units: pd.DataFrame, campus: CampusScenario, hotel: HotelScenario
) -> None:
    assert set(units["true_saving_kwh_th"]) == {0.0}
    assert list(units["predict_year"]) == [y + 1 for y in units["fit_year"]]
    assert set(units["calendar"]) == {f"{START}..{END}"}
    identity = {"campus": (campus.seed, campus.version), "hotel": (hotel.seed, hotel.version)}
    found = zip(units["twin"], units["seed"], units["scenario_version"], strict=True)
    assert all(identity[twin] == (seed, version) for twin, seed, version in found)
    assert all(isinstance(v, str) and v for v in units["barid_version"])


def test_the_units_cover_every_meter_and_every_year_pair(
    build: PlaceboBuild, units: pd.DataFrame, campus: CampusScenario, hotel: HotelScenario
) -> None:
    campus_meters = {f"{b.code}-M-CHW" for b in campus.buildings}
    campus_meters |= {ahu_meter_id(a.id) for b in campus.buildings for a in b.ahus}
    building = hotel.building
    hotel_meters = {building.chw_meter_id} | {ahu_meter_id(a.id) for a in building.ahus}
    hotel_meters |= {building.unit_meter_id(u.id) for u in building.maus}
    hotel_meters |= {building.unit_meter_id(r.id) for r in building.guest_tower.risers}
    pairs = {(2019, 2020), (2020, 2021)}
    expected = {(m, a, b) for m in campus_meters | hotel_meters for a, b in pairs}
    found = list(zip(units["meter"], units["fit_year"], units["predict_year"], strict=True))
    assert len(found) == len(set(found)) == len(build.units)
    assert set(found) == expected
    assert set(units.loc[units["twin"] == "campus", "meter"]) == campus_meters
    assert set(units.loc[units["twin"] == "hotel", "meter"]) == hotel_meters
    named = set(units["fit_series"]) | set(units["predict_series"]) | set(units["fit_weather"])
    assert named <= set(build.files)


def test_the_series_files_are_the_stores_long_form(build: PlaceboBuild, out_dir: Path) -> None:
    frame = pd.read_parquet(out_dir / "campus" / f"{YEARS[0]}.parquet")
    assert list(frame.columns) == ["timestamp", "stream_id", "value"]
    assert set(frame["stream_id"].astype(str)) == {m.meter for m in build.annual_kwh_th if m.twin == "campus"}
    assert pd.DatetimeIndex(frame["timestamp"]).min() == pd.Timestamp(START, tz=TZ)


def test_the_report_names_the_units_their_spread_and_every_file(build: PlaceboBuild) -> None:
    report = placebo_report(build, "out")
    assert report["units"] == len(build.units)
    assert report["pairs"] == [[2019, 2020], [2020, 2021]]
    assert set(report["outputs"]["files"]) == set(build.files)
    assert report["outputs"]["digest"] == build.digest
    assert {"campus building", "campus air_unit", "hotel building", "hotel riser"} <= set(
        report["change_by_role"]
    )
    text = placebo_markdown(report)
    assert "Simulated data" in text and f"**{len(build.units)} units**" in text


# --------------------------------------------------------------------------- the stores are unchanged


def test_installing_the_autosized_equipment_reproduces_the_default_run(
    campus: CampusScenario, weather: Weather, result: SimulationResult
) -> None:
    again = simulate(campus, weather, counterfactuals=False, sizing=result.sizing)
    assert again.streams.keys() == result.streams.keys()
    assert all(np.array_equal(again.streams[k], result.streams[k]) for k in result.streams)


def test_the_hotel_default_run_is_reproduced_by_its_own_sizing(
    hotel: HotelScenario, years_weather: Weather, calendar: pd.DatetimeIndex
) -> None:
    short = hotel_on_calendar(hotel, START, END)
    weather = on_calendar(years_weather, SIZING_YEAR, calendar)
    default = simulate_hotel(short, weather, counterfactuals=False)
    again = simulate_hotel(short, weather, counterfactuals=False, sizing=default.sizing)
    assert np.array_equal(default.actual.meters.building_chw_w, again.actual.meters.building_chw_w)


def test_equipment_for_another_layout_is_refused(
    campus: CampusScenario, sizing: Sizing, years_weather: Weather, calendar: pd.DatetimeIndex
) -> None:
    wrong = replace(sizing, unit_capacity_w=sizing.unit_capacity_w[:-1])
    with pytest.raises(ValueError, match="sizing"):
        _campus_run(campus, wrong, on_calendar(years_weather, YEARS[0], calendar))


# --------------------------------------------------------------------------- the real ERA5 years

RAW = repo_root() / "data" / "raw"
STORE_WEATHER = repo_root() / "stores" / "timeseries" / "qa-doh-campus" / "weather.parquet"


@pytest.mark.data
@pytest.mark.skipif(
    not all((RAW / name).exists() for name in ERA5_YEAR_FILES), reason="ERA5 (D005, D008) not downloaded"
)
def test_every_era5_year_loads_and_2025_is_the_stores_own_weather(
    campus: CampusScenario, tmp_path: Path
) -> None:
    weather = load_weather(
        [RAW / name for name in ERA5_YEAR_FILES], dt.date(2016, 1, 1), dt.date(2025, 12, 31), TZ
    )
    year = calendar_index(dt.date(2025, 1, 1), dt.date(2025, 12, 31), TZ)
    path = tmp_path / "weather.parquet"
    write_weather(campus.weather_station.id, on_calendar(weather, 2025, year), path)
    mine = pd.read_parquet(path)
    store = pd.read_parquet(STORE_WEATHER)
    store = store.loc[pd.DatetimeIndex(store["timestamp"]).year == 2025].reset_index(drop=True)
    assert np.array_equal(mine["stream_id"].astype(str), store["stream_id"].astype(str))
    assert pd.DatetimeIndex(mine["timestamp"]).equals(pd.DatetimeIndex(store["timestamp"]))
    assert np.array_equal(mine["value"].to_numpy(), store["value"].to_numpy())
