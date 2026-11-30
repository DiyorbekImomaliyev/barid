"""``barid stores``: build the registered stores and list the bundles."""

from __future__ import annotations

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from barid.stores.registry import STORES, build, build_order, bundle_path, repo_root

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


@app.command("build")
def build_command(
    store_id: Annotated[str | None, typer.Argument(help="Store id (see `barid stores list`).")] = None,
    all_stores: Annotated[bool, typer.Option("--all", help="Build every registered store.")] = False,
) -> None:
    """Build stores/work/<id>/ and package it as stores/<id>.rl with `relate clone`.

    With ``--all``, a store is built after the stores its spec says it reads (``after``).
    """
    if all_stores == (store_id is not None):
        console.print("[red]give one store id or --all[/]")
        raise typer.Exit(code=2)
    for sid in build_order(STORES) if all_stores else [str(store_id)]:
        if sid not in STORES:
            console.print(f"[red]unknown store {sid!r}[/]; known: {', '.join(sorted(STORES))}")
            raise typer.Exit(code=2)
        result = build(sid)
        counts = ", ".join(f"{k} {v}" for k, v in result.counts.items())
        console.print(f"[green]built[/] {result.bundle} ({result.bytes / 1e6:.2f} MB): {counts}")


@app.command("list")
def list_command() -> None:
    """Show every registered store and the size of its bundle, if built."""
    table = Table("id", "bundle", "size", "licence", "title")
    root = repo_root()
    for spec in sorted(STORES.values(), key=lambda s: s.id):
        path = bundle_path(root, spec.id)
        size = f"{path.stat().st_size / 1e6:.2f} MB" if path.is_file() else "not built"
        table.add_row(spec.id, str(path.relative_to(root)), size, spec.licence, spec.title)
    console.print(table)
