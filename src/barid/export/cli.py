"""``barid export``: write a store's browser bundle for the explorer in ``web/``."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from barid.export.bundle import ExportOptions, export_connection, export_store
from barid.export.graph import Budget
from barid.export.sample import build_sample
from barid.export.wire import ExportError
from barid.store import open_store

_QUERIES = Path(__file__).resolve().parents[3] / "queries"
_DEFAULT = Budget()

# One command, mounted by barid.cli as a sub-app: options may follow the store argument.
app = typer.Typer(
    context_settings={"allow_interspersed_args": True},
    subcommand_metavar="",
    add_completion=False,
)
console = Console()


@app.callback(invoke_without_command=True)
def export(
    store: Annotated[
        Path | None,
        typer.Argument(help="Store to export: a .rl bundle or a folder store.", show_default=False),
    ] = None,
    *,
    out: Annotated[
        Path, typer.Option(help="Bundle folder, e.g. web/public/data/<id>/. Its name becomes the store id.")
    ] = Path("web/public/data/store"),
    max_nodes: Annotated[int, typer.Option(help="Node budget for the browser.")] = _DEFAULT.max_nodes,
    profile_days: Annotated[
        int, typer.Option(help="Recent DayProfiles kept per meter.")
    ] = _DEFAULT.profile_days,
    series_days: Annotated[int, typer.Option(help="Days of daily meter totals per meter.")] = 365,
    mv_series: Annotated[
        Path | None, typer.Option(help="M&V series (.parquet/.csv/.json) with day, baseline_kwh, actual_kwh.")
    ] = None,
    queries: Annotated[Path, typer.Option(help="Query catalogue root.")] = _QUERIES,
    title: Annotated[str | None, typer.Option(help="Display title (default: the Site name).")] = None,
    simulated: Annotated[
        bool | None, typer.Option("--simulated/--measured", help="Override the store's simulated flag.")
    ] = None,
    source: Annotated[
        str | None, typer.Option(help="Provenance shown in the explorer (default: the Site's source).")
    ] = None,
    licence: Annotated[
        str | None,
        typer.Option(
            help="Licence for a store without a Bundle node (default: the Site's licence). "
            "A store's Bundle node states its own licence, and a different one is refused."
        ),
    ] = None,
    sample: Annotated[
        bool, typer.Option("--sample", help="Build and export the small simulated sample campus instead.")
    ] = False,
    audit_pack: Annotated[
        bool,
        typer.Option(
            "--audit-pack/--no-audit-pack",
            help="Write the site's audit pack, <id>.audit.tar, beside the bundle when the store has a ledger",
        ),
    ] = True,
    live_run: Annotated[
        bool,
        typer.Option(
            "--live-run/--no-live-run",
            help="Write live-run.json, a recorded run of the live twin, when the store is a live scene's "
            "twin (replays the scene on a scratch copy of its store: about a minute)",
        ),
    ] = True,
) -> None:
    """Export a store, read-only, as a bundle the browser explorer loads into Relate WASM."""
    options = ExportOptions(
        budget=Budget(max_nodes=max_nodes, profile_days=profile_days),
        series_days=series_days,
        queries=queries,
        mv_series=mv_series,
        simulated=simulated,
        title=title,
        source=source,
        licence=licence,
        sample=sample,
        audit_pack=audit_pack,
        live_run=live_run,
    )
    try:
        if sample:
            with tempfile.TemporaryDirectory(prefix="barid-sample-") as tmp:
                built = build_sample(Path(tmp) / "sample")
                db = open_store(built.path, read_only=True)
                try:
                    manifest = export_connection(
                        db, out, dataset_id=out.name, source_name="sample", options=options, mv=built.mv
                    )
                finally:
                    db.close()
        elif store is None:
            raise typer.BadParameter("give a store path, or --sample", param_hint="STORE")
        else:
            manifest = export_store(store, out, options)
    except ExportError as err:
        console.print(f"[red]export failed:[/] {err}")
        raise typer.Exit(code=1) from err

    counts, subset = manifest["counts"], manifest["subset"]
    console.print(
        f"[green]exported[/] {manifest['id']}: {counts['nodes']:,} nodes, "
        f"{counts['relationships']:,} relationships -> {out}"
    )
    profiles = subset["day_profiles"]
    console.print(
        f"  DayProfiles {profiles['exported']:,} of {profiles['total']:,} "
        f"({profiles['days_per_meter']} days per meter); points {subset['points']['exported']:,} "
        f"of {subset['points']['total']:,}"
    )
    if subset["core"]["exported"] > subset["core"]["budget"]:
        console.print(
            f"[yellow]core graph has {subset['core']['exported']:,} nodes, over the "
            f"{subset['core']['budget']:,}-node budget; the browser will load it more slowly[/]"
        )
    for query_id, reason in manifest["catalog_skipped"].items():
        console.print(f"[yellow]catalogue query {query_id} not exported:[/] {reason}")
    if pack := manifest.get("audit_pack"):
        console.print(
            f"  audit pack {pack['file']} ({pack['bytes'] / 1e3:.0f} kB, {pack['events']} ledger events), "
            f"store fingerprint {pack['store_fingerprint']}",
            highlight=False,
            soft_wrap=True,
        )
