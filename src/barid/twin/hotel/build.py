"""Build the QA-DOH hotel store: weather drivers, simulation, Parquet streams, reports and graph.

The hotel shares the campus's weather station and period, so its drivers are the campus's
committed ``weather.parquet``, copied byte for byte; without it they are rebuilt from the
ERA5 downloads, as the campus builder does. Everything after that is deterministic: the same
scenario file gives the same streams, reports and graph on every build.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pandas as pd

from barid.paths import BuildContext, write_report
from barid.store import open_store, transaction
from barid.twin.era5 import ERA5_FILES, load_weather
from barid.twin.hotel.graph import build_hotel_graph
from barid.twin.hotel.outputs import hotel_calibration, hotel_ground_truth, write_hotel_timeseries
from barid.twin.hotel.reports import hotel_calibration_markdown, hotel_ground_truth_markdown
from barid.twin.hotel.scenario import HotelScenario, load_hotel_scenario
from barid.twin.hotel.series import HotelSeries, hotel_series
from barid.twin.hotel.simulate import HotelResult, simulate_hotel
from barid.twin.outputs import read_weather, write_weather
from barid.twin.scenario import load_scenario

__all__ = ["build_hotel_store", "prepare_hotel_weather", "write_hotel_reports"]

WEATHER_FILE = "weather.parquet"


def _covers(path: Path, hotel: HotelScenario) -> bool:
    """Whether a ``weather.parquet`` holds exactly the hotel period's local hours."""
    if not path.exists():
        return False
    stamps = pd.DatetimeIndex(pd.read_parquet(path, columns=["timestamp"])["timestamp"])
    first = pd.Timestamp(hotel.start, tz=hotel.site.tz)
    last = pd.Timestamp(hotel.end, tz=hotel.site.tz) + pd.Timedelta(hours=23)
    return bool(len(stamps)) and stamps.min() == first and stamps.max() == last


def prepare_hotel_weather(hotel: HotelScenario, root: Path, data_dir: Path, target: Path) -> Path:
    """Write the hotel's ``weather.parquet``: the campus's copy when it covers the period, else ERA5."""
    if _covers(target, hotel):
        return target
    campus = root / "stores" / "timeseries" / load_scenario().id / WEATHER_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    if _covers(campus, hotel):
        shutil.copyfile(campus, target)
        return target
    sources = [data_dir / name for name in ERA5_FILES]
    missing = [str(p) for p in sources if not p.exists()]
    if missing:
        msg = f"{target} cannot be built: {', '.join(missing)} is missing; run `barid data fetch D005` first"
        raise FileNotFoundError(msg)
    write_weather(
        hotel.weather_station.id, load_weather(sources, hotel.start, hotel.end, hotel.site.tz), target
    )
    return target


def write_hotel_reports(result: HotelResult, series: HotelSeries, reports_dir: Path) -> dict[str, Any]:
    """Write ``reports/twin/hotel_ground_truth`` and ``hotel_calibration`` (JSON + Markdown)."""
    truth = hotel_ground_truth(result, series)
    calib = hotel_calibration(result)
    write_report(truth, reports_dir / "twin" / "hotel_ground_truth.json", hotel_ground_truth_markdown(truth))
    write_report(calib, reports_dir / "twin" / "hotel_calibration.json", hotel_calibration_markdown(calib))
    return {"ground_truth": truth, "calibration": calib}


def build_hotel_store(ctx: BuildContext) -> dict[str, int]:
    """Store builder for ``qa-doh-hotel`` (see :mod:`barid.stores.registry`)."""
    hotel = load_hotel_scenario()
    weather_path = prepare_hotel_weather(hotel, ctx.root, ctx.data_dir, ctx.timeseries_dir / WEATHER_FILE)
    result = simulate_hotel(hotel, read_weather(weather_path, hotel.weather_station.id))
    series = hotel_series(result)
    write_hotel_timeseries(series, ctx.timeseries_dir, hotel.weather_station.id)
    write_hotel_reports(result, series, ctx.reports_dir)
    db = open_store(ctx.work_dir)
    try:
        with transaction(db):
            counts = build_hotel_graph(db, result, series)
    finally:
        db.close()
    return counts
