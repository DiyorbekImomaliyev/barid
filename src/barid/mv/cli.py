"""``barid mv``: baseline quality and interval calibration, and measuring interventions on their plans."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import typer
import yaml
from rich.console import Console

from barid.data.bdg2 import Bdg2, require_zenodo
from barid.features.calendar import QATAR
from barid.mv import bdg2_quality, calibrate
from barid.mv.campus import (
    EVERY_DAY,
    PlaceboWindow,
    Verification,
    chart,
    markdown,
    measure,
    minimum_detectable,
    read_series,
    score_twin_placebos,
    true_saving,
    verify,
)
from barid.mv.impact import MeterKind, meter_unit
from barid.mv.outcome import record_outcome
from barid.mv.plan import (
    CANDIDATES,
    SENSITIVITY,
    TWIN_CANDIDATES,
    TWIN_SENSITIVITY,
    FrozenPlan,
    MVPlan,
    PlanChangedError,
    PlanError,
    campus_modes,
    derive_plan,
    freeze_plan,
    frozen_plan,
    plan_from_scenario,
)
from barid.schema import Label
from barid.store import intervention_ids, open_store

REPO_ROOT = Path(__file__).resolve().parents[3]
REPORTS = REPO_ROOT / "reports" / "mv"

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()


@app.command("bdg2-quality")
def bdg2_quality_command(
    out: Annotated[Path, typer.Option(help="Report folder.")] = REPORTS,
    site: Annotated[str | None, typer.Option(help="Only this BDG2 site (default: every site).")] = None,
) -> None:
    """Fit TOWT to every usable BDG2 chilled-water meter and score it against Guideline 14."""
    data = Bdg2()
    require_zenodo(data.root)  # the report is committed: CC BY 4.0 data only
    meters = data.usable_meters(site)
    console.print(f"fitting TOWT to {len(meters)} chilled-water meters")
    summary = bdg2_quality.summarise(bdg2_quality.assess_meters(data, meters), len(meters))
    out.mkdir(parents=True, exist_ok=True)
    (out / "bdg2_baseline_quality.json").write_text(
        json.dumps(summary, indent=1, allow_nan=False) + "\n", encoding="utf-8"
    )
    (out / "bdg2_baseline_quality.md").write_text(bdg2_quality.markdown(summary), encoding="utf-8")
    overall = summary["overall"]
    console.print(
        f"{overall['fit_meets_g14']}/{overall['meters']} meet Guideline 14 in-sample, "
        f"{overall['test_meets_g14']} out-of-sample; wrote {out}/bdg2_baseline_quality.{{json,md}}"
    )


CAMPUS_SCENARIO = REPO_ROOT / "src" / "barid" / "twin" / "scenarios" / "doha_campus.yaml"
HOTEL_SCENARIO = CAMPUS_SCENARIO.with_name("doha_hotel.yaml")
CAMPUS_SERIES = REPO_ROOT / "stores" / "timeseries" / "qa-doh-campus"
"""Series ``barid mv verify`` reads by default: the full campus to 2026-10-31, the only one
whose reporting windows cover both I1 and I2, and the run :data:`CAMPUS_TRUTH` comes from."""
CAMPUS_TRUTH = REPO_ROOT / "reports" / "twin" / "campus_ground_truth.json"
CAMPUS_GRAPH = REPO_ROOT / "stores" / "qa-doh-campus.rl"
"""The graph a plan is derived from (read-only) when no ``--store`` is given."""
PLACEBO_SERIES = REPO_ROOT / "data" / "processed" / "placebo"
PLACEBO_TWIN_REPORT = REPO_ROOT / "reports" / "twin" / "placebo.json"


class Site(StrEnum):
    """The twin an intervention belongs to: it names the placebo twin, the files and the calendar."""

    CAMPUS = "campus"
    HOTEL = "hotel"


@dataclasses.dataclass(frozen=True, slots=True)
class SiteFiles:
    """Where ``barid mv verify`` finds a site's committed store, series, truth and scenario."""

    graph: Path
    series: Path
    truth: Path
    scenario: Path


SITE_FILES = {
    Site.CAMPUS: SiteFiles(CAMPUS_GRAPH, CAMPUS_SERIES, CAMPUS_TRUTH, CAMPUS_SCENARIO),
    Site.HOTEL: SiteFiles(
        REPO_ROOT / "stores" / "qa-doh-hotel.rl",
        REPO_ROOT / "stores" / "timeseries" / "qa-doh-hotel",
        REPO_ROOT / "reports" / "twin" / "hotel_ground_truth.json",
        HOTEL_SCENARIO,
    ),
}


def _holds(graph: Path, intervention: str) -> bool:
    if not graph.exists():
        return False
    return intervention in intervention_ids(graph)


def site_of(intervention: str, store: Path | None) -> Site:
    """The site whose store holds ``intervention``: ``--store`` if given, else a committed store."""
    if store is not None:
        db = open_store(store, read_only=True)
        try:
            rows = db.execute(
                f"MATCH (i:{Label.INTERVENTION} {{id: $id}}) MATCH (b:{Label.BUILDING} {{id: i.building}}) "
                "RETURN b.use_type AS use",
                {"id": intervention},
            ).fetchall()
        finally:
            db.close()
        return Site.HOTEL if rows and rows[0]["use"] == "hotel" else Site.CAMPUS
    for site, files in SITE_FILES.items():
        if _holds(files.graph, intervention):
            return site
    return Site.CAMPUS


class PlanSource(StrEnum):
    """Where a measurement's plan comes from."""

    GRAPH = "graph"
    """Derived from the store's graph and frozen on its work order: the calibrated interval."""
    SCENARIO = "scenario"
    """The scenario's own meter and the Guideline 14 interval, as measured before plans were frozen."""


def _store_meter_kind(store: Path | None, meter: str) -> str:
    """``Meter.kind`` from the store, the source of truth when the meter is there."""
    if store is None or not store.exists():
        return ""
    db = open_store(store, read_only=True)
    try:
        rows = db.execute(
            f"MATCH (m:{Label.METER} {{id: $id}}) RETURN m.kind AS kind", {"id": meter}
        ).fetchall()
    finally:
        db.close()
    return str(rows[0]["kind"]) if rows and rows[0]["kind"] else ""


@app.command("calibrate")
def calibrate_command(
    out: Annotated[Path, typer.Option(help="Report folder.")] = calibrate.REPORT_DIR,
) -> None:
    """Calibrate the savings interval on real BDG2 chilled-water meters and report its coverage."""
    calibrate.run(out)
    console.print(f"wrote the calibration report to {out}")


def _plans(graph: Path, twin: Site = Site.CAMPUS) -> list[MVPlan]:
    """Every intervention of ``graph`` a plan can be derived for (one with periods and a meter)."""
    if not graph.exists():
        return []
    db = open_store(graph, read_only=True)
    try:
        plans: list[MVPlan] = []
        for intervention in intervention_ids(graph):
            try:
                plans.append(derive_plan(db, intervention, twin=str(twin)))
            except PlanError:
                continue
        return plans
    finally:
        db.close()


@app.command("placebo")
def placebo_command(
    out: Annotated[Path, typer.Option(help="Report folder.")] = calibrate.REPORT_DIR,
    *,
    folder: Annotated[Path, typer.Option(help="Placebo series from `barid twin placebo`.")] = PLACEBO_SERIES,
    graph: Annotated[Path, typer.Option(help="Store whose interventions' windows to score.")] = CAMPUS_GRAPH,
    scenario: Annotated[Path, typer.Option(help="Campus scenario YAML (the calendar).")] = CAMPUS_SCENARIO,
    workers: Annotated[int, typer.Option(help="Processes fitting meters in parallel.")] = 4,
    reuse_scores: Annotated[
        bool,
        typer.Option(
            "--reuse-scores",
            help="Summarise the committed unit scores again instead of scoring the series: for a new plan "
            "on a window already scored, when the twins themselves have not changed.",
        ),
    ] = False,
) -> None:
    """Calibrate the savings interval on the twins' placebo units, on every plan's window, and report it."""
    if not reuse_scores and not (folder / "units.csv").exists():
        console.print(f"[red]no placebo units in {folder}[/red]: run `barid twin placebo` first")
        raise typer.Exit(1)
    plans = _plans(graph) + _plans(SITE_FILES[Site.HOTEL].graph, Site.HOTEL)
    windows: dict[str, PlaceboWindow] = {EVERY_DAY.key: EVERY_DAY}
    users: dict[str, list[str]] = {}
    for plan in plans:
        window = PlaceboWindow.of(plan)
        windows[window.key] = window
        users.setdefault(window.key, []).append(plan.intervention)
    raw = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    if reuse_scores:
        scores = calibrate.read_twin_scores()
        unscored = sorted(set(windows) - {s.window for s in scores})
        if unscored:
            console.print(f"[red]no committed scores for {unscored}[/red]: score the series instead")
            raise typer.Exit(1)
    else:
        scores = score_twin_placebos(folder, raw, list(windows.values()), workers=workers)
    real_path = calibrate.REPORT_DIR / calibrate.REPORT_JSON
    real = json.loads(real_path.read_text(encoding="utf-8")) if real_path.exists() else None
    placebo = (
        json.loads(PLACEBO_TWIN_REPORT.read_text(encoding="utf-8")) if PLACEBO_TWIN_REPORT.exists() else {}
    )
    hotel = calibrate.hotel_answer(yaml.safe_load(HOTEL_SCENARIO.read_text(encoding="utf-8")), scores)
    summary = calibrate.twin_summary(scores, users, placebo, real, hotel=hotel)
    calibrate.write_twin_reports(out, summary, None if reuse_scores else scores)
    for w in summary["windows"]:
        pooled = w["pooled"]
        figure = (
            "too few units" if pooled is None else f"{pooled['coverage_pct']} % of {pooled['units']} units"
        )
        console.print(f"{w['key']}: pooled coverage {figure}")
    console.print(f"wrote the twin calibration report to {out}")


def _frozen(store: Path, plan: MVPlan, new_plan: bool) -> FrozenPlan:
    """Freeze ``plan`` on the store's work order (approved on its start date) and return what it holds."""
    at = dt.datetime.combine(plan.reporting[0], dt.time(), tzinfo=ZoneInfo(QATAR.tz))
    db = open_store(store)
    try:
        return freeze_plan(db, plan, at=at, new_version=new_plan)
    finally:
        db.close()


@app.command("verify")
def verify_command(
    intervention: Annotated[str, typer.Option(help="Intervention id, e.g. I1.")],
    *,
    store: Annotated[
        Path | None,
        typer.Option(
            help="Folder store holding the Intervention; the plan is frozen and the Outcome recorded there."
        ),
    ] = None,
    series: Annotated[
        list[Path] | None,
        typer.Option(help="Hourly streams, long (timestamp, stream_id, value) or wide; repeatable."),
    ] = None,
    counterfactual: Annotated[
        Path | None,
        typer.Option(
            help="The same streams simulated with the intervention withheld (gives the true saving)."
        ),
    ] = None,
    ground_truth: Annotated[
        Path | None,
        typer.Option(
            help="Twin ground-truth JSON, used for the true saving without --counterfactual "
            "(default: the site's)."
        ),
    ] = None,
    scenario: Annotated[
        Path | None,
        typer.Option(help="Campus scenario YAML (calendar; the scenario plan); default: the site's."),
    ] = None,
    site: Annotated[
        Site | None,
        typer.Option(help="The twin the intervention belongs to (default: the one whose store holds it)."),
    ] = None,
    plan_source: Annotated[
        PlanSource, typer.Option("--plan", help="graph: the frozen plan; scenario: the Guideline 14 plan.")
    ] = PlanSource.GRAPH,
    new_plan: Annotated[
        bool,
        typer.Option("--new-plan", help="Record a plan that differs from the frozen one as a new version."),
    ] = False,
    simulated: Annotated[bool, typer.Option("--simulated/--measured", help="Label of the data.")] = True,
    plain: Annotated[
        bool, typer.Option("--plain", help="Time-of-week TOWT only (no calendar or humidity candidates).")
    ] = False,
    meter_kind: Annotated[
        MeterKind | None,
        typer.Option(help="Meter kind, when neither the store nor the scenario says (store wins)."),
    ] = None,
    out: Annotated[Path, typer.Option(help="Report folder.")] = REPORTS,
) -> None:
    """Measure an intervention's saving on its plan and write the report.

    The plan comes from the graph (``--store``, else the site's committed store, read-only): the
    meter where the fix acts, its window and the calibrated interval. With ``--store`` it is
    frozen on the work order first, and a plan that differs from the frozen one is refused
    unless ``--new-plan``; the Outcome is then recorded there. The site (campus or hotel) is the
    one whose store holds the intervention; its reports are ``<site>_<id>.*``.
    """
    site = site or site_of(intervention, store)
    files = SITE_FILES[site]
    paths = series or [files.series / "meters.parquet", files.series / "weather.parquet"]
    missing = [p for p in paths if not p.exists()]
    if missing:
        console.print(f"[red]no series at {', '.join(map(str, missing))}[/red]: simulate the {site} first")
        raise typer.Exit(1)
    scenario = scenario or files.scenario
    raw = yaml.safe_load(scenario.read_text(encoding="utf-8"))
    frame = read_series(*paths)
    cf = read_series(counterfactual) if counterfactual is not None else None
    truth = None if cf is not None else true_saving(ground_truth or files.truth, intervention)
    if plan_source is PlanSource.SCENARIO and site is not Site.CAMPUS:
        console.print("[red]the scenario plan is the campus's recorded one[/red]: use --plan graph")
        raise typer.Exit(1)
    if plan_source is PlanSource.SCENARIO:
        plan = plan_from_scenario(scenario, intervention)
        kind = (
            _store_meter_kind(store, plan.meter) or (str(meter_kind) if meter_kind else "") or plan.meter_kind
        )
        if not kind:
            console.print(f"[red]meter kind of {plan.meter} is unknown[/red]: pass --meter-kind")
            raise typer.Exit(1)
        plan = dataclasses.replace(plan, meter_kind=kind)
        v = _scenario_verification(plan, raw, frame, cf, truth, plain=plain)
    else:
        v = _graph_verification(intervention, store, site, raw, frame, cf=cf, truth=truth, new_plan=new_plan)
    outcome = "not recorded (no --store)"
    if store is not None:
        db = open_store(store)
        try:
            outcome = record_outcome(db, intervention, v.outcome(simulated=simulated))
        finally:
            db.close()
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"{site}_{intervention}"
    stem.with_suffix(".json").write_text(
        json.dumps(v.as_dict(simulated=simulated), indent=1, allow_nan=False) + "\n", encoding="utf-8"
    )
    real = calibrate.real_meter_bounds()
    stem.with_suffix(".md").write_text(markdown(v, simulated=simulated, real=real), encoding="utf-8")
    stem.with_suffix(".svg").write_text(chart(v, simulated=simulated), encoding="utf-8")
    v.daily.to_csv(out / f"{site}_{intervention}_daily.csv")
    head = v.headline()
    interval = (
        "no calibrated interval"
        if head["low_kwh"] is None
        else f"90 % interval {head['low_kwh']:,.0f} to {head['high_kwh']:,.0f}"
    )
    console.print(
        f"{intervention} on {head['meter']}: saved {head['saved_kwh']:,.0f} {meter_unit(v.plan.meter_kind)} "
        f"({head['saved_pct']:.1f} %), {interval}; "
        f"verdict {head['verdict']}; Outcome {outcome}; wrote {stem}.{{json,md,svg}}"
    )


def _scenario_verification(
    plan: MVPlan,
    raw: Mapping[str, Any],
    frame: pd.DataFrame,
    cf: pd.DataFrame | None,
    truth: float | None,
    *,
    plain: bool,
) -> Verification:
    """The Guideline 14 measurement on the scenario's meter, every hour (stores recorded before plans)."""

    def calendar(index: pd.DatetimeIndex) -> np.ndarray[Any, np.dtype[np.object_]]:
        return campus_modes(index, raw)

    candidates = CANDIDATES[:1] if plain else (*CANDIDATES, *SENSITIVITY)
    return verify(frame, plan, modes=calendar, candidates=candidates, counterfactual=cf, true_saved_kwh=truth)


def _graph_verification(
    intervention: str,
    store: Path | None,
    site: Site,
    raw: Mapping[str, Any],
    frame: pd.DataFrame,
    *,
    cf: pd.DataFrame | None,
    truth: float | None,
    new_plan: bool,
) -> Verification:
    """The frozen plan's measurement: the meter where the fix acts, its window, the calibrated interval.

    The campus's academic calendar (``raw``) gives the modes and day types of its plans; the hotel
    has none, and its plans need none.
    """
    graph = store if store is not None else SITE_FILES[site].graph
    db = open_store(graph, read_only=True)
    try:
        plan = derive_plan(db, intervention, twin=str(site))
        committed = None if store is not None else frozen_plan(db, intervention)
    finally:
        db.close()
    calendar = raw if site is Site.CAMPUS else None
    scores = calibrate.read_twin_scores()
    summary = calibrate.read_twin_summary()
    bounds = calibrate.twin_bounds(
        scores, plan.twin, plan.role, plan.calibration_key, leave_out=plan.weather_pair
    )
    plan = dataclasses.replace(plan, mds_kwh=minimum_detectable(frame, plan, calendar, bounds))
    version = 0
    if store is not None:
        try:
            frozen = _frozen(store, plan, new_plan)
        except PlanChangedError as error:
            console.print(f"[red]refused[/red]: {error}")
            raise typer.Exit(1) from error
        plan, version = frozen.plan, frozen.version
    elif committed is not None:  # the plan frozen in the committed store is the one measured
        plan, version = committed.plan, committed.version
    return measure(
        frame,
        plan,
        scenario=calendar,
        scores=scores,
        summary=summary,
        candidates=(*TWIN_CANDIDATES[plan.twin], *TWIN_SENSITIVITY[plan.twin]),
        counterfactual=cf,
        true_saved_kwh=truth,
        plan_version=version,
        real=calibrate.real_meter_bounds(),
    )
