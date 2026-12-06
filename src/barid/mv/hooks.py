"""M&V's post-build hooks, which the store registry names by string.

``verify_campus_interventions`` (and ``verify_hotel_interventions`` for the hotel) measures every
intervention the store holds, read from the graph the earlier hooks wrote rather than from the
scenario: layers talk through the graph, and M&V never imports the simulator. Each one derives its
plan from the graph, freezes it on the work order and measures it with the calibrated interval,
running the same code as ``barid mv verify --store``, so a bundle holds exactly the outcomes a user
running that command would get. The stores in :data:`RECORDED_PLAN_STORES` keep the scenario's plan
until their recordings are redone.

``detect_unexplained_energy`` scores every meter against its baseline and writes an ``Anomaly``
for each day it raises (see :mod:`barid.mv.anomaly`); on the simulated campus it also scores
itself against the planted faults and writes ``anomaly_detection.json`` and ``.md`` beside the
other M&V reports.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from barid.features.calendar import calendar_frame
from barid.mv.anomaly import (
    TEST_FROM,
    DetectorConfig,
    MeterScoring,
    anomalies_of,
    detect,
    evaluate,
    planted_faults,
    write_anomalies,
)
from barid.mv.campus import read_series
from barid.mv.cli import PlanSource, Site
from barid.mv.cli import verify_command as mv_verify
from barid.paths import BuildContext, write_report
from barid.schema import Label, Rel
from barid.store import count_rows, intervention_ids, open_store

__all__ = [
    "RECORDED_PLAN_STORES",
    "detect_unexplained_energy",
    "plan_source",
    "verify_campus_interventions",
    "verify_hotel_interventions",
]

CAMPUS_SCENARIO = Path("src") / "barid" / "twin" / "scenarios" / "doha_campus.yaml"

RECORDED_PLAN_STORES = frozenset({"qa-doh-campus-2025"})
"""Stores whose recorded agent sessions read the Outcome of the scenario's plan (the building meter,
every hour, the Guideline 14 interval). They keep that Outcome, so the sessions replay unchanged,
until the sessions are recorded again; then this set is emptied. A store's ``mv_plan`` param
(``graph`` or ``scenario``) overrides it."""


def plan_source(ctx: BuildContext) -> PlanSource:
    """Where this store's measurements take their plan from."""
    default = PlanSource.SCENARIO if ctx.store_id in RECORDED_PLAN_STORES else PlanSource.GRAPH
    return PlanSource(ctx.params.get("mv_plan", default))


def _verify_all(ctx: BuildContext, site: Site, source: PlanSource) -> dict[str, int]:
    series = [ctx.timeseries_dir / "meters.parquet", ctx.timeseries_dir / "weather.parquet"]
    truth = ctx.reports_dir / "twin" / f"{site}_ground_truth.json"
    for intervention in intervention_ids(ctx.work_dir):
        mv_verify(
            intervention=intervention,
            store=ctx.work_dir,
            series=series,
            ground_truth=truth,
            site=site,
            plan_source=source,
            out=ctx.reports_dir / "mv",
        )
    verified = f"MATCH (:{Label.INTERVENTION})-[:{Rel.VERIFIED_BY}]->(o:{Label.OUTCOME}) RETURN count(o) AS n"
    return {"Outcome": count_rows(ctx.work_dir, verified)}


def verify_campus_interventions(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook 3: ``barid mv verify --intervention <id> --store <work dir>`` for each one."""
    return _verify_all(ctx, Site.CAMPUS, plan_source(ctx))


def verify_hotel_interventions(ctx: BuildContext) -> dict[str, int]:
    """The hotel's hook: each work order measured on its frozen plan, as the campus's are."""
    return _verify_all(ctx, Site.HOTEL, PlanSource.GRAPH)


def _meters(store: Path) -> tuple[dict[str, tuple[str, bool]], dict[str, list[str]]]:
    """Every meter's kind and ``simulated`` flag, and the meters of each building, read from the graph."""
    db = open_store(store, read_only=True)
    try:
        rows = db.execute(
            f"MATCH (m:{Label.METER}) OPTIONAL MATCH (m)-[:{Rel.METERS}]->(b:{Label.BUILDING}) "
            "RETURN m.id AS id, m.kind AS kind, coalesce(m.simulated, false) AS simulated, b.id AS building "
            "ORDER BY id"
        ).fetchall()
    finally:
        db.close()
    meters = {str(r["id"]): (str(r["kind"]), bool(r["simulated"])) for r in rows}
    buildings: dict[str, list[str]] = {}
    for r in rows:
        if r["building"] is not None:
            buildings.setdefault(str(r["building"]), []).append(str(r["id"]))
    return meters, buildings


def _calendar_days(scorings: list[MeterScoring]) -> tuple[list[dt.date], list[dt.date]]:
    """Ramadan days and public holidays (Eid included) over the judged days, from the Qatar calendar."""
    days = sorted({d.day for s in scorings for d in s.days})
    if not days:
        return [], []
    frame = calendar_frame(pd.DatetimeIndex(pd.to_datetime(days)))
    return (
        [d for d, flag in zip(days, frame["is_ramadan"], strict=True) if flag],
        [d for d, flag in zip(days, frame["is_holiday"], strict=True) if flag],
    )


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{100.0 * value:.1f} %"


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Unexplained energy: detection on the simulated campus",
        "",
        "Simulated data. The planted faults are the twin's own ground truth.",
        f"Development period (design settled here): scored days before {report['test_from']}. "
        f"Test period (quote this): from {report['test_from']}.",
        "",
    ]
    for name in ("test", "development"):
        block = report["evaluation"][name]
        free = block["fault_free"]
        lines += [
            f"## {name.capitalize()}: {block['from']} to {block['to']}",
            "",
            f"Planted faults found: {block['detected']} of {block['planted_faults']} "
            f"(median delay {block['median_delay_days']} days); not judged, baseline too poor: "
            f"{', '.join(block['not_judged']) or 'none'}. "
            f"Raised days inside a fault window: {_percent(block['day_precision'])} of all raised days "
            "(precision).",
            "",
            f"Fault-free meter-months: {free['meter_months']}; with any alarm: "
            f"{free['meter_months_with_alarm']} ({_percent(free['share_of_months_with_alarm'])}). "
            f"False alarms: {free['raised_meter_days']} of {free['judged_meter_days']} judged meter-days "
            f"({_percent(free['false_alarm_rate_per_day'])}), {free['false_alarm_episodes']} episodes.",
            "",
            "| slice | days | false alarms | rate |",
            "|---|---:|---:|---:|",
        ]
        lines += [
            f"| {k} | {v['days']} | {v['events']} | {_percent(v['rate'])} |"
            for k, v in free["by_slice"].items()
        ]
        lines += [
            "",
            "| fault | meter | found | delay (d) | raised / judged days | measured | planted |",
            "|---|---|---|---:|---:|---:|---:|",
        ]
        lines += [
            f"| {f['fault']}{' (in baseline)' if f['learned_by_baseline'] else ''} | {f['meter']} | "
            f"{'yes' if f['detected'] else 'no'} | {f['delay_days']} | "
            f"{f['raised_days']} / {f['judged_days']} | "
            f"{f['measured_native']} {f['native_unit']} | {f['true_effect_native']} |"
            for f in block["faults"]
        ]
        lines.append("")
    return "\n".join(lines)


def detect_unexplained_energy(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook: write an ``Anomaly`` for every meter-day the detector raises.

    Reads the store's meters from the graph and their hourly series from the store's Parquet
    folder. When the twin's ground truth is beside the reports, also scores the detector against
    the planted faults. A second run writes the same graph and the same report.
    """
    scenario: dict[str, Any] = yaml.safe_load((ctx.root / CAMPUS_SCENARIO).read_text(encoding="utf-8"))
    meters, buildings = _meters(ctx.work_dir)
    series = read_series(ctx.timeseries_dir / "meters.parquet", ctx.timeseries_dir / "weather.parquet")
    config = DetectorConfig()
    scorings = detect(
        series, meters, scenario=scenario, station=str(scenario["weather_station"]["id"]), config=config
    )
    anomalies = [a for s in scorings for a in anomalies_of(s)]
    db = open_store(ctx.work_dir)
    try:
        written = write_anomalies(db, anomalies)
    finally:
        db.close()
    truth_path = ctx.reports_dir / "twin" / "campus_ground_truth.json"
    if truth_path.exists():
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        ramadan, holidays = _calendar_days(scorings)
        report: dict[str, Any] = {
            "simulated": True,
            "store": ctx.store_id,
            "test_from": TEST_FROM.isoformat(),
            "config": dataclasses.asdict(config),
            "meters": {
                s.meter: {
                    "baseline": s.baseline,
                    "baseline_cv_rmse_pct": round(s.baseline_cv_rmse, 1),
                    "judged": s.judged,
                    "judged_days": len(s.days),
                    "unjudged_days": s.unscored_days,
                    "anomalies": sum(d.verdict.raised for d in s.days),
                }
                for s in scorings
            },
            "anomaly_nodes": written,
            "evaluation": evaluate(
                scorings,
                planted_faults(truth, buildings),
                test_from=TEST_FROM,
                ramadan=ramadan,
                holidays=holidays,
            ),
        }
        out = ctx.reports_dir / "mv"
        write_report(report, out / "anomaly_detection.json", _markdown(report))
    return {"Anomaly": written}
