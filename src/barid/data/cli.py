"""``barid data``: list, fetch and verify the datasets under ``data/raw/``.

``fetch`` is idempotent: files already present and matching their pins are left alone, so
it is safe to re-run after an interruption or on a machine that already has the data.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from barid.data.derive import DERIVERS
from barid.data.registry import DATASETS, FAILED, Dataset, FileStatus, fetch, present_variant, verify
from barid.output import JsonOption, emit_json
from barid.paths import repo_root

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()

_STYLE = {
    "ok": "green",
    "fetched": "green",
    "changed": "yellow",
    "missing": "red",
    "mismatch": "red",
    "external": "yellow",
}

DataDir = Annotated[Path | None, typer.Option("--data-dir", help="Raw data root (default: <repo>/data/raw).")]


def _raw_root(data_dir: Path | None) -> Path:
    return data_dir if data_dir is not None else repo_root() / "data" / "raw"


def _selected(dataset_id: str | None, every: bool) -> list[Dataset]:
    if every == (dataset_id is not None):
        console.print("[red]give one dataset id or --all[/]")
        raise typer.Exit(code=2)
    if every:
        return [DATASETS[k] for k in sorted(DATASETS)]
    key = str(dataset_id).upper()
    if key not in DATASETS:
        console.print(f"[red]unknown dataset {dataset_id!r}[/]; known: {', '.join(sorted(DATASETS))}")
        raise typer.Exit(code=2)
    return [DATASETS[key]]


def _report(dataset: Dataset, results: list[FileStatus], *, verbose: bool) -> bool:
    """Print one dataset's outcome; return whether it is usable as pinned."""
    tally = Counter(r.status for r in results)
    summary = ", ".join(f"[{_STYLE[s]}]{n} {s}[/]" for s, n in sorted(tally.items()))
    console.print(f"{dataset.id} {dataset.slug}: {summary}")
    for r in results:
        if verbose or r.status in FAILED or r.status == "changed":
            line = f"  [{_STYLE[r.status]}]{r.status:>8}[/] {r.path}"
            console.print(f"{line}  {r.detail}" if r.detail else line, highlight=False)
    return not any(r.status in FAILED for r in results)


@app.command("list")
def list_command(data_dir: DataDir = None, as_json: JsonOption = False) -> None:
    """Show every registered dataset, its licence and which variant is on disk."""
    root = _raw_root(data_dir)
    rows: list[dict[str, object]] = []
    table = Table("id", "title", "variant on disk", "files", "size", "licence")
    for dataset in (DATASETS[k] for k in sorted(DATASETS)):
        on_disk = present_variant(dataset, root)
        variant = dataset.variant(on_disk)
        rows.append(
            {
                "id": dataset.id,
                "title": dataset.title,
                "variant_on_disk": on_disk,
                "files": len(variant.files),
                "bytes": dataset.total_bytes(on_disk),
                "licence": variant.licence,
            }
        )
        table.add_row(
            dataset.id,
            dataset.title,
            on_disk or "[red]none[/]",
            str(len(variant.files)),
            f"{dataset.total_bytes(on_disk) / 1e6:,.1f} MB",
            variant.licence,
        )
    if as_json:
        emit_json(rows)
        return
    console.print(table)


@app.command("fetch")
def fetch_command(
    dataset_id: Annotated[str | None, typer.Argument(help="Dataset id, e.g. D001.")] = None,
    *,
    every: Annotated[bool, typer.Option("--all", help="Fetch every dataset.")] = False,
    variant: Annotated[
        str | None, typer.Option(help="Variant to fetch (default: the one on disk, else the default).")
    ] = None,
    data_dir: DataDir = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="List every file.")] = False,
) -> None:
    """Download whatever is missing or corrupt; never re-download a verified file."""
    root = _raw_root(data_dir)
    usable = [
        _report(d, list(fetch(d, root, DERIVERS, variant=variant)), verbose=verbose)
        for d in _selected(dataset_id, every)
    ]
    if not all(usable):
        raise typer.Exit(code=1)


@app.command("verify")
def verify_command(
    dataset_id: Annotated[str | None, typer.Argument(help="Dataset id, e.g. D001.")] = None,
    *,
    every: Annotated[bool, typer.Option("--all", help="Verify every dataset.")] = False,
    variant: Annotated[str | None, typer.Option(help="Variant to verify (default: the one on disk).")] = None,
    quick: Annotated[bool, typer.Option(help="Compare sizes only, without hashing.")] = False,
    data_dir: DataDir = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="List every file.")] = False,
) -> None:
    """Check files against their pinned sizes and checksums; exit 1 if any is missing or wrong."""
    root = _raw_root(data_dir)
    usable = [
        _report(d, list(verify(d, root, variant=variant, quick=quick)), verbose=verbose)
        for d in _selected(dataset_id, every)
    ]
    if not all(usable):
        target = dataset_id or "--all"
        typer.echo(
            f"next: `barid data fetch {target}` downloads what is missing or wrong; then verify again",
            err=True,
        )
        raise typer.Exit(code=1)
