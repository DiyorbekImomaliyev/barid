"""Weather-swap placebo runs: each twin with no fix, driven by one weather year and then the next.

A placebo unit is one chilled-water meter and a pair of weather years: a baseline is fitted on
year ``Y`` and scored on ``Y + 1`` with nothing changed but the weather, so the true saving is
zero by construction, and the spread of the savings measured on many units is how wide an
honest interval must be (split conformal, as in :mod:`barid.mv.calibrate`).

Each twin runs its 2025 calendar (timetable, holidays, terms, bookings and occupancy, all drawn
from its seed) with no planted fault and no intervention, on the equipment its store installs:
autosized once, over the store's design period, on the store's own weather. Weather year ``Y``
is laid on the calendar by local date and hour (2025-07-01 14:00 gets ``Y``-07-01 14:00); the
29 February of a leap year has no calendar day and is left out. Schedules, occupancy, equipment
and sensor-noise draws are therefore the same in every year; only the outdoor air and sun differ.

The weather years are ERA5 for Doha, 2016-2025 (Open-Meteo, CC BY 4.0; datasets D005 and D008
under ``data/raw``). ``barid twin placebo`` rebuilds the outputs into ``data/processed/placebo``
(not committed) and records each file's SHA-256 in ``reports/twin/placebo.json``, so a rebuild
shows whether it produced the same bytes:

``weather/<Y>.parquet``
    the weather station's streams of year ``Y`` on the calendar, rounded as the stores keep them;
``campus/<Y>.parquet``, ``hotel/<Y>.parquet``
    every placebo meter's hourly chilled water, kWh_th, with the meter noise the stores carry;
``units.csv``
    one row per unit with its truth: the true saving (zero), the weather years, the seed, the
    meter and the twin's scenario version.

The Parquet files have the stores' long form (``timestamp``, ``stream_id``, ``value``), so a
reader of the store streams (:func:`barid.mv.campus.read_series`) reads them unchanged.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from barid import __version__
from barid.paths import write_report
from barid.twin.era5 import Weather, load_weather
from barid.twin.hotel.scenario import HotelScenario, load_hotel_scenario
from barid.twin.hotel.series import hotel_meter_series
from barid.twin.hotel.simulate import HotelSizing, simulate_hotel
from barid.twin.outputs import long_frame, read_weather, write_parquet, write_weather
from barid.twin.scenario import CampusScenario, load_scenario
from barid.twin.simulate import Sizing, simulate

__all__ = [
    "CALENDAR_YEAR",
    "ERA5_YEAR_FILES",
    "OUTPUT_DIR",
    "REPORT",
    "TRUE_SAVING_KWH_TH",
    "UNITS_FILE",
    "WEATHER_YEARS",
    "PlaceboBuild",
    "PlaceboMeter",
    "PlaceboTwin",
    "PlaceboUnit",
    "build_placebos",
    "calendar_index",
    "campus_on_calendar",
    "campus_sizing",
    "campus_twin",
    "committed_digest",
    "hotel_on_calendar",
    "hotel_sizing",
    "hotel_twin",
    "on_calendar",
    "placebo_markdown",
    "placebo_report",
    "run_placebos",
    "write_placebo_report",
]

FloatArray = npt.NDArray[np.float64]

CALENDAR_YEAR = 2025
WEATHER_YEARS = tuple(range(2016, 2026))
ERA5_YEAR_FILES = (
    "D008_doha_weather_2018_2022/doha_hourly_era5_2015_12_31.csv",
    "D005_doha_weather/doha_hourly_era5_2016_2017.csv",
    "D008_doha_weather_2018_2022/doha_hourly_era5_2018_2022.csv",
    "D005_doha_weather/doha_hourly_era5_2023_2025.csv",
)
"""ERA5 extracts below ``data/raw`` holding every local hour of 2016-2025, oldest first."""
OUTPUT_DIR = Path("data") / "processed" / "placebo"
"""Where the placebo series are rebuilt, relative to the repository root."""
REPORT = Path("reports") / "twin" / "placebo.json"
UNITS_FILE = "units.csv"
TRUE_SAVING_KWH_TH = 0.0

CHILLED_WATER = "chilledwater"
BUILDING_METER = "Building_Chilled_Water_Meter"
BUILDING, AIR_UNIT, RISER = "building", "air_unit", "riser"
ROLES = (BUILDING, AIR_UNIT, RISER)
"""Meter roles: a building's own meter, an air-handling unit's branch, a guest-room riser."""


@dataclass(frozen=True, slots=True, order=True)
class PlaceboMeter:
    """A chilled-water meter that carries placebo units."""

    twin: str
    meter: str
    role: str
    building: str


@dataclass(frozen=True, slots=True)
class PlaceboUnit:
    """One meter fitted on one weather year and scored on the next; nothing else changes."""

    meter: PlaceboMeter
    fit_year: int
    predict_year: int

    @property
    def id(self) -> str:
        return f"{self.meter.meter}:{self.fit_year}-{self.predict_year}"


@dataclass(frozen=True)
class PlaceboTwin:
    """A twin set up for placebo runs: its identity, and its meters under any weather year."""

    name: str
    scenario: str
    version: int
    seed: int
    station: str
    read: Callable[[Weather], dict[PlaceboMeter, FloatArray]]
    """Hourly chilled water (kWh_th) of every placebo meter, the calendar driven by ``weather``."""


@dataclass(frozen=True)
class PlaceboBuild:
    """What one build wrote: its units, the annual cooling per meter and year, and file checksums."""

    start: dt.date
    end: dt.date
    years: tuple[int, ...]
    twins: tuple[PlaceboTwin, ...]
    units: tuple[PlaceboUnit, ...]
    annual_kwh_th: dict[PlaceboMeter, dict[int, float]]
    weather_means: dict[int, dict[str, float]]
    files: dict[str, str]
    """SHA-256 of every written file, by path relative to the output folder."""

    @property
    def pairs(self) -> list[tuple[int, int]]:
        return year_pairs(self.years)

    @property
    def digest(self) -> str:
        """One checksum over every file: equal digests mean byte-identical builds."""
        lines = "".join(f"{path} {sha}\n" for path, sha in sorted(self.files.items()))
        return hashlib.sha256(lines.encode()).hexdigest()


def year_pairs(years: Sequence[int]) -> list[tuple[int, int]]:
    """(fit, predict) pairs: each year with the next, where both were run."""
    return [(y, y + 1) for y in years if y + 1 in years]


# --------------------------------------------------------------------------- weather years


def calendar_index(start: dt.date, end: dt.date, tz: str) -> pd.DatetimeIndex:
    """Every local hour of ``start``..``end`` (interval-beginning), as the twins step."""
    return pd.date_range(
        pd.Timestamp(start, tz=tz), pd.Timestamp(end, tz=tz) + pd.Timedelta(hours=23), freq="h"
    )


def on_calendar(weather: Weather, year: int, calendar: pd.DatetimeIndex) -> Weather:
    """Weather year ``year`` on the calendar's hours: each takes the same local date and hour of ``year``."""
    source = pd.DatetimeIndex([stamp.replace(year=year) for stamp in calendar])
    rows = weather.index.get_indexer(source)
    if (rows < 0).any():
        missing = source[rows < 0]
        msg = f"the weather lacks {missing.min()} .. {missing.max()} of year {year}"
        raise ValueError(msg)
    arrays = {f.name: getattr(weather, f.name)[rows] for f in fields(weather) if f.name != "index"}
    return replace(weather, index=calendar, **arrays)


# --------------------------------------------------------------------------- twins


def campus_on_calendar(campus: CampusScenario, start: dt.date, end: dt.date) -> CampusScenario:
    """The campus over ``start``..``end`` with no planted fault and no intervention."""
    period = {"start": start, "end": end}
    return campus.model_copy(
        update={"period": period, "design_period": dict(period), "scenarios": (), "interventions": ()}
    )


def campus_sizing(campus: CampusScenario, weather: Weather) -> Sizing:
    """The equipment the campus store installs: its own autosizing, on its own weather.

    The sizing run is fault-free whatever is planted, so this is the store's sizing exactly.
    """
    return simulate(campus, weather, counterfactuals=False).sizing


def campus_twin(campus: CampusScenario, sizing: Sizing, start: dt.date, end: dt.date) -> PlaceboTwin:
    """The campus on ``start``..``end``, fault-free, on fixed equipment; meters of each building and AHU.

    The plant's meter is left out: it meters production, storage shifts included, not a
    boundary on which a fix is measured.
    """
    placebo = campus_on_calendar(campus, start, end)
    buildings = {b.id for b in campus.buildings}

    def read(weather: Weather) -> dict[PlaceboMeter, FloatArray]:
        result = simulate(placebo, weather, counterfactuals=False, sizing=sizing)
        meters = {
            PlaceboMeter(
                "campus",
                info.stream_id,
                BUILDING if info.brick_class == BUILDING_METER else AIR_UNIT,
                info.building,
            ): result.streams[info.stream_id]
            for info in result.stream_info.values()
            if info.kind == CHILLED_WATER and info.building in buildings
        }
        return dict(sorted(meters.items()))

    return PlaceboTwin("campus", campus.id, campus.version, campus.seed, campus.weather_station.id, read)


def hotel_on_calendar(hotel: HotelScenario, start: dt.date, end: dt.date) -> HotelScenario:
    """The hotel over ``start``..``end`` with no planted fault and no work order."""
    period = {"start": start, "end": end}
    return hotel.model_copy(
        update={"period": period, "design_period": dict(period), "scenarios": (), "interventions": ()}
    )


def hotel_sizing(hotel: HotelScenario, weather: Weather) -> HotelSizing:
    """The equipment the hotel store installs: its own autosizing, on its own weather."""
    return simulate_hotel(hotel, weather, counterfactuals=False).sizing


def hotel_twin(hotel: HotelScenario, sizing: HotelSizing, start: dt.date, end: dt.date) -> PlaceboTwin:
    """The hotel on ``start``..``end``, fault-free, on fixed equipment; every chilled-water meter."""
    placebo = hotel_on_calendar(hotel, start, end)

    def read(weather: Weather) -> dict[PlaceboMeter, FloatArray]:
        result = simulate_hotel(placebo, weather, counterfactuals=False, sizing=sizing)
        series = hotel_meter_series(result)
        risers = set(result.layout.risers)
        meters: dict[PlaceboMeter, FloatArray] = {}
        for stream_id, stream in series.streams.items():
            info = stream.info
            if info.kind != CHILLED_WATER:
                continue
            if info.brick_class == BUILDING_METER:
                role = BUILDING
            else:
                role = RISER if info.entity in risers else AIR_UNIT
            meters[PlaceboMeter("hotel", stream_id, role, info.building)] = series.hourly[stream_id]
        return dict(sorted(meters.items()))

    return PlaceboTwin("hotel", hotel.id, hotel.version, hotel.seed, hotel.weather_station.id, read)


# --------------------------------------------------------------------------- build


def _unit_rows(
    units: Sequence[PlaceboUnit], twins: Sequence[PlaceboTwin], start: dt.date, end: dt.date
) -> pd.DataFrame:
    """One row per unit, carrying its truth and where its series are."""
    by_name = {t.name: t for t in twins}
    rows: list[dict[str, Any]] = []
    for unit in units:
        m, twin = unit.meter, by_name[unit.meter.twin]
        rows.append(
            {
                "unit": unit.id,
                "twin": m.twin,
                "meter": m.meter,
                "role": m.role,
                "building": m.building,
                "fit_year": unit.fit_year,
                "predict_year": unit.predict_year,
                "calendar": f"{start}..{end}",
                "true_saving_kwh_th": TRUE_SAVING_KWH_TH,
                "seed": twin.seed,
                "scenario": twin.scenario,
                "scenario_version": twin.version,
                "barid_version": __version__,
                "fit_series": f"{m.twin}/{unit.fit_year}.parquet",
                "predict_series": f"{m.twin}/{unit.predict_year}.parquet",
                "fit_weather": f"weather/{unit.fit_year}.parquet",
                "predict_weather": f"weather/{unit.predict_year}.parquet",
            }
        )
    return pd.DataFrame(rows)


def build_placebos(
    twins: Sequence[PlaceboTwin],
    weather: Weather,
    years: Sequence[int],
    *,
    start: dt.date,
    end: dt.date,
    out_dir: Path,
) -> PlaceboBuild:
    """Run every twin once per weather year on the calendar ``start``..``end`` and write the units.

    ``weather`` holds the local hours of every year in ``years`` on those dates. Each year's
    drivers are written first and read back, so a twin runs on exactly the values its file
    keeps, as the stores' twins do. Units pair each year with the next.
    """
    stations = {t.station for t in twins}
    if len(stations) != 1:
        msg = f"the twins read different weather stations: {', '.join(sorted(stations))}"
        raise ValueError(msg)
    (station,) = stations
    calendar = calendar_index(start, end, str(weather.index.tz))
    annual: dict[PlaceboMeter, dict[int, float]] = {}
    means: dict[int, dict[str, float]] = {}
    paths: list[Path] = []
    for year in years:
        path = out_dir / "weather" / f"{year}.parquet"
        write_weather(station, on_calendar(weather, year, calendar), path)
        stored = read_weather(path, station)
        paths.append(path)
        means[year] = {
            "t_out_c": round(float(stored.t_out.mean()), 2),
            "t_dew_c": round(float(stored.t_dew.mean()), 2),
        }
        for twin in twins:
            meters = twin.read(stored)
            target = out_dir / twin.name / f"{year}.parquet"
            target.parent.mkdir(parents=True, exist_ok=True)
            write_parquet(long_frame(calendar, {m.meter: v for m, v in meters.items()}), target)
            paths.append(target)
            for meter, values in meters.items():
                annual.setdefault(meter, {})[year] = float(np.sum(values, dtype=np.float64))
    units = tuple(PlaceboUnit(m, a, b) for m in sorted(annual) for a, b in year_pairs(years))
    table = out_dir / UNITS_FILE
    _unit_rows(units, twins, start, end).to_csv(table, index=False, lineterminator="\n")
    paths.append(table)
    files = {p.relative_to(out_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    return PlaceboBuild(start, end, tuple(years), tuple(twins), units, annual, means, files)


def run_placebos(root: Path, data_dir: Path, out_dir: Path) -> PlaceboBuild:
    """Both twins on the 2025 calendar under every ERA5 year 2016-2025 (``barid twin placebo``).

    The equipment is sized on each store's committed weather, so this needs ``stores/timeseries``
    as committed, and D005 and D008 under ``data_dir``.
    """
    sources = [data_dir / name for name in ERA5_YEAR_FILES]
    missing = [str(p) for p in sources if not p.exists()]
    if missing:
        msg = f"{', '.join(missing)} missing; run `barid data fetch D005` and `barid data fetch D008`"
        raise FileNotFoundError(msg)
    campus, hotel = load_scenario(), load_hotel_scenario()
    stores = root / "stores" / "timeseries"
    campus_weather = read_weather(stores / campus.id / "weather.parquet", campus.weather_station.id)
    hotel_weather = read_weather(stores / hotel.id / "weather.parquet", hotel.weather_station.id)
    start, end = dt.date(CALENDAR_YEAR, 1, 1), dt.date(CALENDAR_YEAR, 12, 31)
    twins = (
        campus_twin(campus, campus_sizing(campus, campus_weather), start, end),
        hotel_twin(hotel, hotel_sizing(hotel, hotel_weather), start, end),
    )
    first, last = dt.date(WEATHER_YEARS[0], 1, 1), dt.date(WEATHER_YEARS[-1], 12, 31)
    weather = load_weather(sources, first, last, campus.site.tz)
    return build_placebos(twins, weather, WEATHER_YEARS, start=start, end=end, out_dir=out_dir)


# --------------------------------------------------------------------------- report


def _pct(value: float) -> float:
    return round(100.0 * value, 2)


def _spread(changes: Sequence[float]) -> dict[str, Any]:
    """Year-to-year changes (fractions) summarised in percent."""
    values = np.asarray(changes, dtype=np.float64)
    if not len(values):
        return {"units": 0}
    return {
        "units": len(values),
        "mean_pct": _pct(float(values.mean())),
        "sd_pct": _pct(float(values.std(ddof=1))) if len(values) > 1 else None,
        "min_pct": _pct(float(values.min())),
        "max_pct": _pct(float(values.max())),
        "median_abs_pct": _pct(float(np.median(np.abs(values)))),
    }


def _changes(annual: dict[int, float], pairs: Sequence[tuple[int, int]]) -> list[float]:
    """(predict - fit) / fit of the annual cooling, for every pair whose fit year cooled at all."""
    return [(annual[b] - annual[a]) / annual[a] for a, b in pairs if annual[a] > 0.0]


def _building_cooling(build: PlaceboBuild, twin: str) -> dict[str, float]:
    """MWh_th of the twin's building meters, by weather year."""
    meters = [m for m in build.annual_kwh_th if m.twin == twin and m.role == BUILDING]
    return {str(y): round(sum(build.annual_kwh_th[m][y] for m in meters) / 1000.0, 1) for y in build.years}


def placebo_report(build: PlaceboBuild, folder: str) -> dict[str, Any]:
    """The units, their truth, the no-fix year-to-year change per meter, and the file checksums.

    ``folder`` is where the files were written, as the report should name it (repository-relative).
    """
    twin_order = [t.name for t in build.twins]
    meters = sorted(
        build.annual_kwh_th, key=lambda m: (twin_order.index(m.twin), ROLES.index(m.role), m.meter)
    )
    per_meter: list[dict[str, Any]] = []
    groups: dict[str, list[float]] = {}
    for m in meters:
        changes = _changes(build.annual_kwh_th[m], build.pairs)
        groups.setdefault(f"{m.twin} {m.role}", []).extend(changes)
        mean_mwh = float(np.mean(list(build.annual_kwh_th[m].values()))) / 1000.0
        per_meter.append(
            {"meter": m.meter, "twin": m.twin, "role": m.role, "building": m.building}
            | {"annual_mwh_th": round(mean_mwh, 1)}
            | _spread(changes)
        )
    twins = {
        t.name: {
            "scenario": t.scenario,
            "scenario_version": t.version,
            "seed": t.seed,
            "meters": {
                role: sum(1 for m in meters if m.twin == t.name and m.role == role)
                for role in ROLES
                if any(m.twin == t.name and m.role == role for m in meters)
            },
        }
        for t in build.twins
    }
    return {
        "data": "simulated: fictional twins driven by real ERA5 weather for Doha",
        "calendar": {"start": str(build.start), "end": str(build.end)},
        "weather_years": list(build.years),
        "pairs": [list(p) for p in build.pairs],
        "true_saving_kwh_th": TRUE_SAVING_KWH_TH,
        "barid_version": __version__,
        "twins": twins,
        "units": len(build.units),
        "weather": {
            "source": "ERA5 hourly reanalysis via Open-Meteo, datasets D005 and D008",
            "attribution": [
                "Weather data by Open-Meteo.com (CC BY 4.0)",
                "Contains modified Copernicus Climate Change Service information",
            ],
            "leap_day": "29 February of a leap weather year is left out: the calendar has none",
            "annual_means": {str(y): v for y, v in build.weather_means.items()},
        },
        "building_cooling_mwh_th": {t.name: _building_cooling(build, t.name) for t in build.twins},
        "change_by_role": {name: _spread(values) for name, values in groups.items()},
        "change_by_meter": per_meter,
        "outputs": {
            "folder": folder,
            "rebuild": "barid twin placebo",
            "digest": build.digest,
            "files": {path: {"sha256": sha} for path, sha in sorted(build.files.items())},
        },
    }


def _signed(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.1f}"


def _units_line(report: dict[str, Any]) -> str:
    pairs = len(report["pairs"])
    meters = sum(n for t in report["twins"].values() for n in t["meters"].values())
    parts = "; ".join(
        f"{name} " + " + ".join(f"{n} {role.replace('_', ' ')}" for role, n in t["meters"].items())
        for name, t in report["twins"].items()
    )
    return f"**{report['units']} units**: {pairs} year pairs x {meters} meters ({parts})."


def placebo_markdown(report: dict[str, Any]) -> str:
    """The short human summary of :func:`placebo_report`."""
    years, twins, roles = report["weather_years"], list(report["twins"]), report["change_by_role"]
    lines = [
        "# Weather-swap placebo units",
        "",
        "> Simulated data. The campus and the hotel are fictional twins; only the weather is real "
        "(ERA5 for Doha via Open-Meteo, CC BY 4.0; contains modified Copernicus Climate Change "
        "Service information).",
        "",
        f"Each twin runs its calendar ({report['calendar']['start']} .. {report['calendar']['end']}) "
        f"once per weather year {years[0]}-{years[-1]}, with no planted fault and no intervention, "
        "on the equipment its store installs. Schedules, occupancy, bookings, equipment and meter "
        "noise are the same in every year; only the weather differs. A unit is one chilled-water "
        "meter fitted on year Y and scored on year Y + 1, so its true saving is "
        f"{report['true_saving_kwh_th']:.0f} kWh_th by construction.",
        "",
        _units_line(report),
        "",
        "## Weather years on the calendar",
        "",
        "| year | mean dry bulb degC | mean dew point degC | "
        + " | ".join(f"{name} buildings MWh_th" for name in twins)
        + " |",
        "|---|---|---|" + "---|" * len(twins),
    ]
    for year in years:
        w = report["weather"]["annual_means"][str(year)]
        cooling = " | ".join(f"{report['building_cooling_mwh_th'][name][str(year)]:,.1f}" for name in twins)
        lines.append(f"| {year} | {w['t_out_c']:.2f} | {w['t_dew_c']:.2f} | {cooling} |")
    lines += [
        "",
        "## Year-to-year change in annual cooling with no fix",
        "",
        "Change = (cooling in Y + 1 - cooling in Y) / cooling in Y, on the metered series, with no model.",
        "",
        "| meters | units | mean % | SD % | min % | max % | median abs % |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, s in roles.items():
        if not s["units"]:
            continue
        lines.append(
            f"| {name.replace('_', ' ')} | {s['units']} | {_signed(s['mean_pct'])} | "
            f"{_signed(s['sd_pct']).lstrip('+')} | {_signed(s['min_pct'])} | {_signed(s['max_pct'])} | "
            f"{s['median_abs_pct']:.1f} |"
        )
    building = roles.get(f"campus {BUILDING}", {})
    if building.get("units"):
        largest = max(abs(building["min_pct"]), abs(building["max_pct"]))
        lines += [
            "",
            f"With no fix at all, a campus building's annual cooling moves by a median "
            f"{building['median_abs_pct']:.1f} % from one year to the next, and by up to {largest:.1f} %. "
            "Comparing years cannot tell a fix smaller than that from the weather. A weather-normalised "
            "baseline removes part of this change; the placebo calibration measures what is left.",
        ]
    lines += [
        "",
        "## Per meter",
        "",
        "| meter | twin | role | mean annual MWh_th | SD % | min % | max % |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in report["change_by_meter"]:
        if not m["units"]:
            continue
        lines.append(
            f"| {m['meter']} | {m['twin']} | {m['role'].replace('_', ' ')} | {m['annual_mwh_th']:,.1f} | "
            f"{_signed(m['sd_pct']).lstrip('+')} | {_signed(m['min_pct'])} | {_signed(m['max_pct'])} |"
        )
    outputs = report["outputs"]
    lines += [
        "",
        "## Files",
        "",
        f"`{outputs['rebuild']}` rebuilds {len(outputs['files'])} files in `{outputs['folder']}` "
        f"(not committed): one weather file and one series file per twin for each year, and "
        f"`{UNITS_FILE}`, each unit's truth (true saving, weather years, seed, meter, scenario "
        "version). Every file's SHA-256 is in `placebo.json`; the digest over all of them is "
        f"`{outputs['digest']}`.",
        "",
    ]
    return "\n".join(lines)


def write_placebo_report(build: PlaceboBuild, folder: str, json_path: Path) -> dict[str, Any]:
    """Write ``placebo.json`` and ``placebo.md`` beside it; return the report."""
    report = placebo_report(build, folder)
    write_report(report, json_path, placebo_markdown(report))
    return report


def committed_digest(json_path: Path) -> str | None:
    """The digest of the build a written report describes, if there is one."""
    if not json_path.exists():
        return None
    data: dict[str, Any] = json.loads(json_path.read_text(encoding="utf-8"))
    digest = data.get("outputs", {}).get("digest")
    return None if digest is None else str(digest)
