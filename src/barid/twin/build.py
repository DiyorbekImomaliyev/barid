"""Build the QA-DOH campus: weather drivers, simulation, Parquet streams, reports and graph.

One function per artefact so the CLI can run any of them alone; the store builder runs
them all. The simulation reads the committed ``weather.parquet`` rather than the raw ERA5
download, so anyone with the repository can rebuild the store byte-for-byte.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from barid.store import open_store, transaction
from barid.stores.registry import BuildContext
from barid.twin.campus import build_graph
from barid.twin.era5 import ERA5_FILE, load_weather
from barid.twin.outputs import (
    bdg2_reference,
    calibration,
    ground_truth,
    read_weather,
    write_report,
    write_timeseries,
    write_weather,
)
from barid.twin.reports import calibration_markdown, ground_truth_markdown
from barid.twin.scenario import CampusScenario, load_scenario
from barid.twin.simulate import SimulationResult, simulate

__all__ = ["build_campus_store", "prepare_weather", "simulate_campus", "write_campus_reports"]

WEATHER_FILE = "weather.parquet"


def prepare_weather(
    campus: CampusScenario, data_dir: Path, timeseries_dir: Path, *, force: bool = False
) -> Path:
    """Write ``weather.parquet`` from the ERA5 download, unless it already exists."""
    target = timeseries_dir / WEATHER_FILE
    if target.exists() and not force:
        return target
    source = data_dir / ERA5_FILE
    if not source.exists():
        msg = f"{target} is missing and so is {source}; run `barid data fetch D005` first"
        raise FileNotFoundError(msg)
    weather = load_weather(source, campus.start, campus.end, campus.site.tz)
    write_weather(campus.weather_station.id, weather, target)
    return target


def simulate_campus(
    data_dir: Path, timeseries_dir: Path, *, counterfactuals: bool = True
) -> SimulationResult:
    """Simulate the campus from the committed weather drivers."""
    campus = load_scenario()
    weather = read_weather(prepare_weather(campus, data_dir, timeseries_dir), campus.weather_station.id)
    return simulate(campus, weather, counterfactuals=counterfactuals)


def write_campus_reports(result: SimulationResult, reports_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Write ``reports/twin/campus_calibration`` and ``campus_ground_truth`` (JSON + MD)."""
    truth = ground_truth(result)
    calib = calibration(result, bdg2_reference(data_dir))
    write_report(truth, reports_dir / "twin" / "campus_ground_truth.json", ground_truth_markdown(truth))
    write_report(calib, reports_dir / "twin" / "campus_calibration.json", calibration_markdown(calib))
    return {"ground_truth": truth, "calibration": calib}


def build_campus_store(ctx: BuildContext) -> dict[str, int]:
    """Store builder for ``qa-doh-campus`` (see :mod:`barid.stores.registry`)."""
    result = simulate_campus(ctx.data_dir, ctx.timeseries_dir)
    write_timeseries(result, ctx.timeseries_dir)
    write_campus_reports(result, ctx.reports_dir, ctx.data_dir)
    db = open_store(ctx.work_dir)
    try:
        with transaction(db):
            counts = build_graph(db, result)
    finally:
        db.close()
    return counts
