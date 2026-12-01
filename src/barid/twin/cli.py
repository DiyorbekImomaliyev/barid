"""``barid twin``: the Doha campus twin, and Brick models mapped onto Barid's graph type."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from barid.paths import repo_root
from barid.twin.brick import map_model, parse, to_interchange
from barid.twin.brick_classes import build_table, table_path
from barid.twin.build import prepare_weather, simulate_campus, write_campus_reports
from barid.twin.outputs import write_timeseries
from barid.twin.placebo import OUTPUT_DIR, REPORT, committed_digest, run_placebos, write_placebo_report
from barid.twin.scenario import load_scenario

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()

_CAMPUS = "qa-doh-campus"


def _timeseries_dir(root: Path) -> Path:
    return root / "stores" / "timeseries" / _CAMPUS


@app.command("weather")
def weather_command(
    force: Annotated[bool, typer.Option(help="Rewrite weather.parquet even if it exists.")] = False,
) -> None:
    """Prepare the campus weather drivers from the ERA5 download (data/raw/D005)."""
    root = repo_root()
    path = prepare_weather(load_scenario(), root / "data" / "raw", _timeseries_dir(root), force=force)
    console.print(f"[green]weather drivers[/] {path} ({path.stat().st_size / 1e6:.2f} MB)")


@app.command("simulate")
def simulate_command() -> None:
    """Simulate the campus and write its Parquet streams and reports (no graph)."""
    root = repo_root()
    data_dir = root / "data" / "raw"
    result = simulate_campus(data_dir, _timeseries_dir(root))
    sizes = write_timeseries(result, _timeseries_dir(root))
    reports = write_campus_reports(result, root / "reports", data_dir)
    campus = reports["calibration"]["campus"]
    console.print(
        f"[green]streams[/] {len(result.streams)}: "
        + ", ".join(f"{k} {v / 1e6:.2f} MB" for k, v in sizes.items())
    )
    console.print(
        f"site EUI {campus['site_eui_kwh_per_m2_yr']} kWh/m2/yr, "
        f"chilled water {campus['chw_kwh_th_per_m2_yr']} kWh_th/m2/yr"
    )


@app.command("placebo")
def placebo_command() -> None:
    """Run the weather-swap placebos (both twins, no fix, ERA5 2016-2025); write their units and report."""
    root = repo_root()
    started = time.perf_counter()
    previous = committed_digest(root / REPORT)
    try:
        build = run_placebos(root, root / "data" / "raw", root / OUTPUT_DIR)
    except FileNotFoundError as err:
        console.print(f"[red]{err}[/]")
        raise typer.Exit(code=1) from err
    write_placebo_report(build, OUTPUT_DIR.as_posix(), root / REPORT)
    elapsed = time.perf_counter() - started
    if previous is None:
        verdict = "no earlier report to compare"
    else:
        verdict = (
            "the same bytes as the report's" if previous == build.digest else "changed from the report's"
        )
    console.print(
        f"[green]placebo units[/] {len(build.units)} in {elapsed:.0f} s; "
        f"{len(build.files)} files in {OUTPUT_DIR.as_posix()}"
    )
    console.print(f"digest {build.digest}: {verdict}")


@app.command("brick-classes")
def brick_classes_command() -> None:
    """Regenerate the committed Brick/REC class table from the Brick ontologies in data/raw."""
    raw = repo_root() / "data" / "raw"
    ontologies = {
        "1.2.1": raw / "D003_bts" / "Brick_v1.2.1.ttl",
        "1.4.4": raw / "D002_mortar" / "ontology" / "Brick-1.4.4.ttl",
        "1.5.0": raw / "D002_mortar" / "ontology" / "Brick-1.5.0.ttl",
    }
    missing = [str(p) for p in ontologies.values() if not p.is_file()]
    if missing:
        console.print(
            f"[red]missing ontologies[/] {', '.join(missing)}; run `barid data fetch D002` and D003"
        )
        raise typer.Exit(code=1)
    table = build_table(ontologies)
    path = table_path()
    path.write_text(json.dumps(table, indent=0, separators=(",", ":")) + "\n", encoding="utf-8")
    console.print(f"[green]class table[/] {path} ({len(table['classes'])} classes)")


@app.command("brick-export")
def brick_export_command(
    model: Annotated[Path, typer.Argument(help="Brick model in Turtle.", exists=True, dir_okay=False)],
    building: Annotated[str, typer.Option(help="Id prefix for every entity, e.g. BTS-A.")],
    out: Annotated[Path, typer.Option("--out", "-o", help="Interchange JSON for `relate run brick-import`.")],
) -> None:
    """Map a Brick model and write the interchange JSON the brick-import extension loads."""
    text = model.read_text(encoding="utf-8")
    mapped = map_model(parse(text), building)
    document = to_interchange(mapped, source=model.name, text=text)
    out.write_text(json.dumps(document, separators=(",", ":")) + "\n", encoding="utf-8")
    nodes, rels = len(document["nodes"]), len(document["relationships"])
    console.print(f"[green]exported[/] {out}: {nodes} nodes, {rels} relationships")
