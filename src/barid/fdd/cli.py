"""``barid fdd``: run the rules on a store, evaluate them, and measure which Brick models they fit."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from barid.fdd.campus import evaluate_campus, summarise_campus
from barid.fdd.campus_report import write_campus_reports
from barid.fdd.config import FddConfig, WeatherThresholds
from barid.fdd.coverage import coverage, coverage_markdown
from barid.fdd.engine import fault_records, run_rules
from barid.fdd.estimate import (
    with_beyond_record_estimates,
    with_estimates,
    with_fan_coil_cooling,
    with_unscheduled_cooling,
)
from barid.fdd.evaluate import evaluate_lbnl, summarise
from barid.fdd.gaps import Gap, find_gaps, stream_refs
from barid.fdd.hotel import evaluate_hotel, hotel_config, load_truth, run_hotel, summarise_hotel
from barid.fdd.hotel_cards import score_cards
from barid.fdd.hotel_report import write_hotel_reports
from barid.fdd.lbnl import SDAHU_DIR
from barid.fdd.lbnl_store import LBNL_STORE_ID, build_lbnl_store
from barid.fdd.report import write_reports
from barid.fdd.roles import unbound_reasons
from barid.fdd.rules import rules_for
from barid.fdd.series import ParquetSource, source_for
from barid.fdd.writer import write_gaps, write_run
from barid.paths import repo_root, write_report
from barid.store import open_store
from barid.twin.scenario import load_scenario

app = typer.Typer(
    no_args_is_help=True, add_completion=False, help="Run and evaluate the fault-detection rules."
)
console = Console()

REPO_ROOT = Path(__file__).resolve().parents[3]
CAMPUS_STORE = REPO_ROOT / "stores" / "qa-doh-campus.rl"
"""The store ``barid fdd campus`` scores by default: the campus to 2026-10-31, the only store that
holds every planted fault (S1-S5 in 2024-2025, S6-S9 still running when the data ends). The
2025 snapshot the recorded sessions judge holds the same 2024-2025 values."""
CAMPUS_SCENARIO = REPO_ROOT / "src" / "barid" / "twin" / "scenarios" / "doha_campus.yaml"
HOTEL_STORE = REPO_ROOT / "stores" / "qa-doh-hotel.rl"
HOTEL_TRUTH = REPO_ROOT / "reports" / "twin" / "hotel_ground_truth.json"
"""The hotel twin's planted faults (H1-H8) as the twin wrote them; scoring reads only this file."""


@app.command()
def run(
    *,
    store: Annotated[Path, typer.Option(help="Store to bind the rules in and write faults to.")],
    series: Annotated[
        Path | None,
        typer.Option(help="Folder of long-form Parquet series [default: stores/timeseries/<store name>]."),
    ] = None,
    rule: Annotated[list[str] | None, typer.Option(help="Only these rule ids (repeatable).")] = None,
    equipment: Annotated[list[str] | None, typer.Option(help="Only this equipment id (repeatable).")] = None,
    scenario: Annotated[str | None, typer.Option(help="Tag the faults with a scenario name.")] = None,
    tz: Annotated[str, typer.Option(help="Time zone of naive timestamps in the series.")] = "Asia/Qatar",
    write: Annotated[bool, typer.Option(help="Write Rule and Fault nodes (--no-write only reports).")] = True,
    output: Annotated[Path | None, typer.Option(help="Also write the fault cases to this JSON file.")] = None,
    weather_aware: Annotated[
        bool,
        typer.Option(help="Leave hours beyond the site's design weather out of the zone comfort rule."),
    ] = False,
    gaps: Annotated[
        bool, typer.Option(help="Also report silent streams as data gaps (a full run only).")
    ] = True,
) -> None:
    """Bind every rule through the graph, judge the bound series, and write the faults found."""
    config = FddConfig(weather=WeatherThresholds(aware=weather_aware))
    source = source_for(series or REPO_ROOT / "stores" / "timeseries" / store.name.removesuffix(".rl"), tz=tz)
    db = open_store(store, read_only=not write)
    result = run_rules(db, source, config, rules=rules_for(rule), equipment=equipment)
    records = with_estimates(fault_records(result, config, scenario=scenario), source, tz)
    records = with_beyond_record_estimates(db, records, source, tz)
    records = with_unscheduled_cooling(db, records, result, source, config=config, tz=tz)
    records = with_fan_coil_cooling(db, records, result, source)
    silent: list[Gap] = []
    if gaps and rule is None and equipment is None and scenario is None:
        refs = stream_refs(db)
        silent, _ = find_gaps(db, source, config, refs=refs)
        if write:
            write_gaps(db, silent, [r.stream for r in refs], config)
    if write:
        write_run(db, result, records, config, scenario=scenario)
    reasons = unbound_reasons(db, result.unbound)
    db.close()

    table = Table("rule", "equipment", "first seen", "last seen", "severity", "status")
    for record in records:
        table.add_row(
            record.rule.id,
            record.equipment_id,
            f"{record.case.first_seen:%Y-%m-%d %H:%M}",
            f"{record.case.last_seen:%Y-%m-%d %H:%M}",
            f"{record.severity:.2f} {record.severity_level}",
            record.status,
        )
    console.print(table)
    console.print(
        f"{len(result.detections)} bindings evaluated, {len(records)} fault cases"
        + (" written" if write else " (not written)")
        + f"; unbound: {', '.join(result.unbound) or 'none'}"
    )
    if silent:
        console.print(f"{len(silent)} data gap(s): {', '.join(sorted({g.ref.node for g in silent})[:10])}")
    for rule_id, reason in reasons.items():
        console.print(f"[dim]{rule_id}[/]: {reason}")
    for binding, reason in result.no_data:
        console.print(f"[yellow]no data[/] {binding.rule.id} on {binding.equipment_id}: {reason}")
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {
                "id": r.id,
                "rule_id": r.rule.id,
                "diagnosis": r.rule.diagnosis.value,
                "equipment_id": r.equipment_id,
                "first_seen": r.case.first_seen.isoformat(),
                "last_seen": r.case.last_seen.isoformat(),
                "detected_at": r.case.detected_at.isoformat(),
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at is not None else None,
                "active_minutes": r.case.active_minutes,
                "episodes": [[e.start.isoformat(), e.end.isoformat()] for e in r.case.episodes],
                "severity": r.severity,
                "status": r.status,
            }
            for r in records
        ]
        output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


@app.command()
def evaluate(
    *,
    data_dir: Annotated[Path, typer.Option(help="Folder holding the LBNL SDAHU files.")] = SDAHU_DIR,
    out: Annotated[Path, typer.Option(help="Where to write lbnl_eval.{json,md,svg}.")] = REPO_ROOT
    / "reports"
    / "fdd",
    store: Annotated[
        Path | None, typer.Option(help="Also package the LBNL store, with its faults, as this .rl bundle.")
    ] = REPO_ROOT / "stores" / f"{LBNL_STORE_ID}.rl",
    package: Annotated[bool, typer.Option(help="Package the store (--no-package skips it).")] = True,
) -> None:
    """Score the rules on the LBNL single-duct AHU files at the pre-declared thresholds."""
    evaluation = evaluate_lbnl(data_dir)
    summary = summarise(evaluation)
    for path in write_reports(summary, out):
        console.print(f"wrote {path}")
    full = summary["variants"]["all_points"]
    console.print(f"false-alarm rate on fault-free days: {full['false_alarm_rate']}")
    for name, metric in full["classes"].items():
        console.print(f"  {name:<22} P {metric['precision']}  R {metric['recall']}  F1 {metric['f1']}")
    if package and store:
        counts = build_lbnl_store(store, evaluation=evaluation, data_dir=data_dir)
        console.print(f"packaged {store} ({counts['points']} points, {counts['faults']} faults)")


def _shown(path: Path) -> str:
    """A path relative to the repository when it is inside it, for reports that are committed."""
    resolved = path.resolve()
    return str(resolved.relative_to(REPO_ROOT)) if resolved.is_relative_to(REPO_ROOT) else str(path)


@app.command()
def campus(
    *,
    store: Annotated[
        Path, typer.Option(help="The campus store (opened read-only); by default the full campus store.")
    ] = CAMPUS_STORE,
    series: Annotated[
        Path | None,
        typer.Option(help="Folder of long-form Parquet series [default: stores/timeseries/<store name>]."),
    ] = None,
    scenario_file: Annotated[
        Path, typer.Option(help="Campus scenario YAML holding the planted faults.")
    ] = CAMPUS_SCENARIO,
    out: Annotated[Path, typer.Option(help="Where to write campus_scenarios.{json,md}.")] = REPO_ROOT
    / "reports"
    / "fdd",
) -> None:
    """Score the rules against the faults planted in the campus twin, without writing to the store."""
    plan = load_scenario(scenario_file)
    source = ParquetSource(series or REPO_ROOT / "stores" / "timeseries" / store.name.removesuffix(".rl"))
    db = open_store(store, read_only=True)
    evaluation = evaluate_campus(db, source, plan.scenarios, tz=plan.site.tz)
    db.close()
    summary = summarise_campus(evaluation, store=_shown(store), scenario_file=_shown(scenario_file))
    for path in write_campus_reports(summary, out):
        console.print(f"wrote {path}")
    for fault in summary["faults"]:
        score = fault["combined"]
        console.print(
            f"  {fault['id']} {fault['kind']:<32} P {score['precision']}  R {score['recall']}"
            f"  first alarm {score['first_alarm']}"
        )


@app.command()
def hotel(
    *,
    store: Annotated[Path, typer.Option(help="The hotel store (opened read-only).")] = HOTEL_STORE,
    series: Annotated[
        Path | None,
        typer.Option(help="Folder of long-form Parquet series [default: stores/timeseries/<store name>]."),
    ] = None,
    truth: Annotated[Path, typer.Option(help="The twin's ground-truth file (H1-H8).")] = HOTEL_TRUTH,
    tz: Annotated[str, typer.Option(help="The hotel's time zone.")] = "Asia/Qatar",
    out: Annotated[Path, typer.Option(help="Where to write hotel_scenarios.{json,md}.")] = REPO_ROOT
    / "reports"
    / "fdd",
) -> None:
    """Score the rules against the faults planted in the hotel twin, without writing to the store."""
    config = hotel_config()
    source = source_for(series or REPO_ROOT / "stores" / "timeseries" / store.name.removesuffix(".rl"), tz=tz)
    db = open_store(store, read_only=True)
    truths = load_truth(truth, db)
    result, records = run_hotel(db, source, config, tz=tz)
    cards = score_cards(db, truths, tz=tz)
    db.close()
    evaluation = evaluate_hotel(result, truths, config, tz=tz, records=records)
    summary = summarise_hotel(evaluation, store=_shown(store), ground_truth=_shown(truth))
    summary["cards"] = cards
    for path in write_hotel_reports(summary, out):
        console.print(f"wrote {path}")
    for fault in summary["faults"]:
        console.print(
            f"  {fault['id']} {fault['rule']:<34} {'found' if fault['found'] else 'MISSED':<6}"
            f"  detect {fault['hours_to_detect']} h  FA {fault['false_alarms']}  P {fault['precision']}"
        )
    console.print(f"  cards: {cards['open']} open, {cards['ended']} ended")


@app.command("brick-coverage")
def brick_coverage_command() -> None:
    """Map every Mortar, BTS and LBNL Brick model and write reports/twin/brick_coverage.{json,md}."""
    root = repo_root()
    payload = coverage(root / "data" / "raw", root / "queries")
    if not payload["sources"]:
        console.print("[red]no Brick models under data/raw[/]; run `barid data fetch` for D002, D003, D004")
        raise typer.Exit(code=1)
    out = root / "reports" / "twin" / "brick_coverage.json"
    write_report(payload, out, coverage_markdown(payload))
    models = sum(s["models"] for s in payload["sources"].values())
    console.print(f"[green]coverage[/] {out} ({models} models)")
