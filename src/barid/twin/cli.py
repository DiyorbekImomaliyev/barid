"""``barid twin``: the Doha campus twin (weather drivers, simulation, reports)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from barid.stores.registry import repo_root
from barid.twin.build import prepare_weather, simulate_campus, write_campus_reports
from barid.twin.outputs import write_timeseries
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
