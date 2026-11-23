"""``barid mv``: baseline quality on BDG2 and Guideline 14 verification of interventions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from barid.federated.bdg2 import Bdg2
from barid.mv import bdg2_quality
from barid.mv.campus import chart, markdown, plan_from_scenario, read_series, verify
from barid.mv.outcome import record_outcome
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
CAMPUS_SERIES = REPO_ROOT / "stores" / "timeseries" / "qa-doh-campus" / "streams.parquet"


@app.command("verify")
def verify_command(
    store: Annotated[Path, typer.Option(help="Folder store holding the Intervention node.")],
    intervention: Annotated[str, typer.Option(help="Intervention id, e.g. I1.")],
    *,
    series: Annotated[
        Path, typer.Option(help="Wide hourly streams (.parquet/.csv), one column per stream id.")
    ] = CAMPUS_SERIES,
    counterfactual: Annotated[
        Path | None,
        typer.Option(
            help="The same streams simulated with the intervention withheld (gives the true saving)."
        ),
    ] = None,
    scenario: Annotated[Path, typer.Option(help="Campus scenario YAML with the M&V plan.")] = CAMPUS_SCENARIO,
    simulated: Annotated[bool, typer.Option("--simulated/--measured", help="Label of the data.")] = True,
    out: Annotated[Path, typer.Option(help="Report folder.")] = REPORTS,
) -> None:
    """Verify an intervention's saving with TOWT and Guideline 14; record the Outcome in the store."""
    plan = plan_from_scenario(scenario, intervention)
    if not series.exists():
        console.print(f"[red]no series at {series}[/red]: simulate the campus first (the twin writes it)")
        raise typer.Exit(1)
    cf = read_series(counterfactual) if counterfactual is not None else None
    v = verify(read_series(series), plan, counterfactual=cf)
    extra: dict[str, object] = {"meter": plan.meter, "baseline_start": plan.baseline[0].isoformat()}
    extra["reporting_end"] = plan.reporting[1].isoformat()
    if v.true_saved_kwh is not None:
        extra["true_saved_kwh"] = round(v.true_saved_kwh, 1)
        extra["true_in_interval"] = v.truth_in_interval
    db = open_store(store)
    try:
        outcome = record_outcome(db, intervention, v.result, simulated=simulated, extra=extra)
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
        f"90 % CI {r.ci_low:,.0f} to {r.ci_high:,.0f}; Outcome {outcome} recorded; "
        f"wrote {stem}.{{json,md,svg}}"
    )
