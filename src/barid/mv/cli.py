"""``barid mv``: baseline quality on BDG2 and Guideline 14 verification of interventions."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Annotated, Any

import numpy as np
import pandas as pd
import typer
import yaml
from rich.console import Console

from barid.data.bdg2 import Bdg2, require_zenodo
from barid.mv import bdg2_quality, calibrate
from barid.mv.campus import (
    CANDIDATES,
    SENSITIVITY,
    campus_modes,
    chart,
    markdown,
    plan_from_scenario,
    read_series,
    true_saving,
    verify,
)
from barid.mv.impact import MeterKind
from barid.mv.outcome import record_outcome
from barid.schema import Label
from barid.store import open_store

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
CAMPUS_SERIES = REPO_ROOT / "stores" / "timeseries" / "qa-doh-campus"
"""Series ``barid mv verify`` reads by default: the full campus to 2026-10-31, the only one
whose reporting windows cover both I1 and I2, and the run :data:`CAMPUS_TRUTH` comes from."""
CAMPUS_TRUTH = REPO_ROOT / "reports" / "twin" / "campus_ground_truth.json"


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


@app.command("verify")
def verify_command(
    intervention: Annotated[str, typer.Option(help="Intervention id, e.g. I1.")],
    *,
    store: Annotated[
        Path | None,
        typer.Option(help="Folder store holding the Intervention node; the Outcome is recorded there."),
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
        Path, typer.Option(help="Twin ground-truth JSON, used for the true saving without --counterfactual.")
    ] = CAMPUS_TRUTH,
    scenario: Annotated[Path, typer.Option(help="Campus scenario YAML with the M&V plan.")] = CAMPUS_SCENARIO,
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
    """Verify an intervention's saving with TOWT and Guideline 14 and write the report.

    With ``--store``, also record the Outcome: ``(Intervention)-[:VERIFIED_BY]->(Outcome)``.
    """
    plan = plan_from_scenario(scenario, intervention)
    kind = _store_meter_kind(store, plan.meter) or (str(meter_kind) if meter_kind else "") or plan.meter_kind
    if not kind:
        console.print(f"[red]meter kind of {plan.meter} is unknown[/red]: pass --meter-kind")
        raise typer.Exit(1)
    plan = dataclasses.replace(plan, meter_kind=kind)
    paths = series or [CAMPUS_SERIES / "meters.parquet", CAMPUS_SERIES / "weather.parquet"]
    missing = [p for p in paths if not p.exists()]
    if missing:
        console.print(f"[red]no series at {', '.join(map(str, missing))}[/red]: simulate the campus first")
        raise typer.Exit(1)
    cf = read_series(counterfactual) if counterfactual is not None else None
    truth = None if cf is not None else true_saving(ground_truth, intervention)
    raw = yaml.safe_load(scenario.read_text(encoding="utf-8"))

    def calendar(index: pd.DatetimeIndex) -> np.ndarray[Any, np.dtype[np.object_]]:
        return campus_modes(index, raw)

    candidates = CANDIDATES[:1] if plain else (*CANDIDATES, *SENSITIVITY)
    v = verify(
        read_series(*paths),
        plan,
        modes=calendar,
        candidates=candidates,
        counterfactual=cf,
        true_saved_kwh=truth,
    )
    outcome = "not recorded (no --store)"
    if store is not None:
        db = open_store(store)
        try:
            outcome = record_outcome(db, intervention, v.outcome(simulated=simulated))
        finally:
            db.close()
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"campus_{intervention}"
    stem.with_suffix(".json").write_text(
        json.dumps(v.as_dict(simulated=simulated), indent=1, allow_nan=False) + "\n", encoding="utf-8"
    )
    stem.with_suffix(".md").write_text(markdown(v, simulated=simulated), encoding="utf-8")
    stem.with_suffix(".svg").write_text(chart(v, simulated=simulated), encoding="utf-8")
    v.daily.to_csv(out / f"campus_{intervention}_daily.csv")
    r = v.result
    console.print(
        f"{intervention}: saved {r.saved_kwh:,.0f} kWh ({r.saved_pct:.1f} %), "
        f"90 % CI {r.ci_low:,.0f} to {r.ci_high:,.0f}; Outcome {outcome}; "
        f"wrote {stem}.{{json,md,svg}}"
    )
