"""Build the QA-DOH campus: weather drivers, simulation, Parquet streams, reports and graph.

One function per artefact so the CLI can run any of them alone; the store builder runs
them all. The simulation reads the committed ``weather.parquet`` rather than the raw ERA5
download, so anyone with the repository can rebuild the store byte-for-byte.

Two stores come from the one scenario. ``qa-doh-campus`` covers the whole simulated period;
``qa-doh-campus-2025`` is the campus as it stood on its ``horizon`` (a StoreSpec param),
cut from the same full-horizon run with :meth:`SimulationResult.until`. Both share the
weather drivers of ``stores/timeseries/qa-doh-campus``; the snapshot writes its cut streams
under its own id, and its reports, which repeat the full store's on a shorter period, to
its work area rather than over ``reports/``.

The campus store's post-build hooks (see :mod:`barid.stores.registry`) then play out the
operational story on the finished graph, in order: the operator approves the interventions
dated by the horizon, the fault rules run over the simulated streams and write their Fault
nodes, and M&V verifies each intervention and records its Outcome. Each hook calls the same
code as the matching CLI command (``barid fdd run --store``, ``barid mv verify --store``),
so the bundle holds exactly what a user running those commands would get.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd

from barid.fdd.cli import run as fdd_run
from barid.mv.cli import verify_command as mv_verify
from barid.schema import Label, Rel
from barid.store import open_store, transaction
from barid.stores.registry import BuildContext
from barid.twin.campus import build_graph, write_interventions
from barid.twin.era5 import ERA5_FILES, load_weather
from barid.twin.outputs import (
    bdg2_reference,
    calibration,
    cut_weather,
    ground_truth,
    read_weather,
    write_report,
    write_timeseries,
    write_weather,
)
from barid.twin.reports import calibration_markdown, ground_truth_markdown
from barid.twin.scenario import CampusScenario, load_scenario
from barid.twin.simulate import SimulationResult, simulate

__all__ = [
    "build_campus_store",
    "detect_campus_faults",
    "prepare_weather",
    "simulate_campus",
    "store_campus",
    "store_reports_dir",
    "verify_campus_interventions",
    "write_campus_interventions",
    "write_campus_reports",
]

WEATHER_FILE = "weather.parquet"


def _covers(path: Path, campus: CampusScenario) -> bool:
    """Whether ``weather.parquet`` holds exactly the scenario period's local hours."""
    stamps = pd.DatetimeIndex(pd.read_parquet(path, columns=["timestamp"])["timestamp"])
    first = pd.Timestamp(campus.start, tz=campus.site.tz)
    last = pd.Timestamp(campus.end, tz=campus.site.tz) + pd.Timedelta(hours=23)
    return bool(len(stamps)) and stamps.min() == first and stamps.max() == last


def prepare_weather(
    campus: CampusScenario, data_dir: Path, timeseries_dir: Path, *, force: bool = False
) -> Path:
    """Write ``weather.parquet`` from the ERA5 downloads, unless it already covers the period.

    A copy for a shorter period is rewritten whole; the hours it had come out identical,
    because they are derived from the same pinned extracts by the same code.
    """
    target = timeseries_dir / WEATHER_FILE
    if target.exists() and not force and _covers(target, campus):
        return target
    sources = [data_dir / name for name in ERA5_FILES]
    missing = [str(p) for p in sources if not p.exists()]
    if missing:
        msg = f"{target} does not cover the scenario period and {', '.join(missing)} is missing; "
        msg += "run `barid data fetch D005` first"
        raise FileNotFoundError(msg)
    weather = load_weather(sources, campus.start, campus.end, campus.site.tz)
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
    """Write ``reports/twin/campus_calibration`` and ``campus_ground_truth`` (JSON + MD).

    Calibration covers the design period: the campus was tuned to those two full years, and
    a part year would skew annual intensities with its season.
    """
    truth = ground_truth(result)
    calib = calibration(result.until(result.campus.design_end), bdg2_reference(data_dir))
    write_report(truth, reports_dir / "twin" / "campus_ground_truth.json", ground_truth_markdown(truth))
    write_report(calib, reports_dir / "twin" / "campus_calibration.json", calibration_markdown(calib))
    return {"ground_truth": truth, "calibration": calib}


def _weather_dir(ctx: BuildContext) -> Path:
    """The full-period weather drivers every campus store shares (``stores/timeseries/<campus>``)."""
    return ctx.root / "stores" / "timeseries" / load_scenario().id


def _horizon(ctx: BuildContext) -> dt.date | None:
    """The store's ``horizon`` param, or None for the whole scenario period."""
    value = ctx.params.get("horizon")
    return dt.date.fromisoformat(value) if value else None


def store_campus(ctx: BuildContext) -> CampusScenario:
    """The scenario as this store knows it: cut at its horizon, if it has one."""
    campus, horizon = load_scenario(), _horizon(ctx)
    return campus if horizon is None else campus.until(horizon)


def store_reports_dir(ctx: BuildContext) -> Path:
    """``reports/`` for the full-period store; a snapshot's own folder beside its work store."""
    return ctx.reports_dir if _horizon(ctx) is None else ctx.work_dir.with_name(f"{ctx.store_id}-reports")


def build_campus_store(ctx: BuildContext) -> dict[str, int]:
    """Store builder for the campus stores (see :mod:`barid.stores.registry`).

    The simulation always runs to the end of the scenario period; a store with a horizon
    keeps the run's cut at it, which equals a run that ended there.
    """
    result = simulate_campus(ctx.data_dir, _weather_dir(ctx))
    horizon = _horizon(ctx)
    if horizon is not None:
        result = result.until(horizon)
        cut_weather(_weather_dir(ctx) / WEATHER_FILE, ctx.timeseries_dir / WEATHER_FILE, horizon)
    write_timeseries(result, ctx.timeseries_dir)
    write_campus_reports(result, store_reports_dir(ctx), ctx.data_dir)
    db = open_store(ctx.work_dir)
    try:
        with transaction(db):
            counts = build_graph(db, result)
    finally:
        db.close()
    return counts


def _count(ctx: BuildContext, statement: str) -> int:
    db = open_store(ctx.work_dir, read_only=True)
    try:
        return int(db.execute(statement).fetchall()[0]["n"])
    finally:
        db.close()


def write_campus_interventions(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook 1: the interventions dated by the horizon, approved and applied."""
    db = open_store(ctx.work_dir)
    try:
        with transaction(db):
            return write_interventions(db, store_campus(ctx))
    finally:
        db.close()


def detect_campus_faults(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook 2: ``barid fdd run --store <work dir>`` over the campus streams."""
    fdd_run(store=ctx.work_dir, series=ctx.timeseries_dir)
    return {"Fault": _count(ctx, f"MATCH (f:{Label.FAULT}) RETURN count(f) AS n")}


def verify_campus_interventions(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook 3: ``barid mv verify --intervention <id> --store <work dir>`` for each one."""
    series = [ctx.timeseries_dir / "meters.parquet", ctx.timeseries_dir / WEATHER_FILE]
    reports = store_reports_dir(ctx)
    truth = reports / "twin" / "campus_ground_truth.json"
    for item in store_campus(ctx).interventions:
        mv_verify(
            intervention=item.id,
            store=ctx.work_dir,
            series=series,
            ground_truth=truth,
            out=reports / "mv",
        )
    verified = f"MATCH (:{Label.INTERVENTION})-[:{Rel.VERIFIED_BY}]->(o:{Label.OUTCOME}) RETURN count(o) AS n"
    return {"Outcome": _count(ctx, verified)}
