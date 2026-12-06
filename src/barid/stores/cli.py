"""``barid stores``: build the registered stores, list the bundles, fingerprint and reproduce them."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from barid.stores.fingerprint import (
    FINGERPRINTS,
    Entry,
    committed_bundles,
    describe,
    read_entries,
    update_entries,
    write_entries,
)
from barid.stores.registry import STORES, build, build_order, bundle_path, repo_root
from barid.stores.reproduce import SITE_STORES, reproduce

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


@app.command("build")
def build_command(
    store_id: Annotated[str | None, typer.Argument(help="Store id (see `barid stores list`).")] = None,
    all_stores: Annotated[bool, typer.Option("--all", help="Build every registered store.")] = False,
) -> None:
    """Build stores/work/<id>/ and package it as stores/<id>.rl with `relate clone`.

    With ``--all``, a store is built after the stores its spec says it reads (``after``). Each
    store's line in stores/FINGERPRINTS is then rewritten.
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
        if result.bundle.is_file():
            entry, _ = describe(result.bundle)
            update_entries({entry.store: entry})
            console.print(f"fingerprint {entry.fingerprint} (stores/FINGERPRINTS)", highlight=False)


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


def _store_path(name: str) -> Path:
    """A store given as a path, or as the id of a committed bundle."""
    path = Path(name)
    if path.exists():
        return path
    if name in STORES and bundle_path(repo_root(), name).exists():
        return bundle_path(repo_root(), name)
    console.print(f"[red]no store at {name}[/]: give a store path or the id of a committed bundle")
    raise typer.Exit(code=2)


@app.command("fingerprint")
def fingerprint_command(
    stores: Annotated[
        list[str] | None,
        typer.Argument(
            help="Stores (paths or committed ids); default: every committed bundle.", show_default=False
        ),
    ] = None,
    check: Annotated[
        bool, typer.Option("--check", help="Compare the committed bundles with stores/FINGERPRINTS.")
    ] = False,
    write: Annotated[
        bool, typer.Option("--write", help="Rewrite stores/FINGERPRINTS from the committed bundles.")
    ] = False,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print each fingerprint with its per-label and per-type digests.")
    ] = False,
) -> None:
    """Print a store's content fingerprint: a digest of the graph it holds, not of its file.

    The same graph has the same fingerprint as a .rl bundle, a folder store or a json-codec clone.
    """
    if (check or write) and stores:
        console.print("[red]--check and --write read the committed bundles; give no store[/]")
        raise typer.Exit(code=2)
    paths = [_store_path(s) for s in stores] if stores else committed_bundles()
    described = [describe(path) for path in paths]
    if write:
        write_entries(entry for entry, _ in described)
        console.print(f"wrote {len(described)} fingerprints to {FINGERPRINTS.relative_to(repo_root())}")
        return
    if check:
        _check([entry for entry, _ in described])
        return
    for (entry, found), path in zip(described, paths, strict=True):
        if as_json:
            console.print_json(json.dumps({"store": str(path), **found.to_json()}))
        else:
            console.print(
                f"{entry.fingerprint}  {entry.nodes} nodes  {entry.relationships} relationships  {path}",
                highlight=False,
                soft_wrap=True,
            )


def _check(entries: list[Entry]) -> None:
    expected = read_entries()
    failed = 0
    for entry in entries:
        line = expected.get(entry.store)
        if line is not None and line.fingerprint == entry.fingerprint:
            console.print(f"ok       {entry.store:<24} {entry.fingerprint}", highlight=False, soft_wrap=True)
            continue
        failed += 1
        stated = line.fingerprint if line else "no line"
        console.print(
            f"[red]DIFFERS[/]  {entry.store:<24} {entry.fingerprint}; stores/FINGERPRINTS: {stated}",
            highlight=False,
            soft_wrap=True,
        )
    for missing in sorted(set(expected) - {e.store for e in entries}):
        failed += 1
        console.print(
            f"[red]MISSING[/]  {missing:<24} listed in stores/FINGERPRINTS, no bundle", highlight=False
        )
    if failed:
        console.print(
            "Rebuild the store, or run `barid stores fingerprint --write` after a deliberate change."
        )
        raise typer.Exit(code=1)


def _clock(seconds: float) -> str:
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m{rest:02d}s"


@app.command("reproduce")
def reproduce_command(
    stores: Annotated[
        list[str] | None,
        typer.Argument(help=f"Store ids; default: {', '.join(SITE_STORES)}.", show_default=False),
    ] = None,
    scratch: Annotated[
        Path | None, typer.Option(help="Empty folder to build in; default: a new temporary folder.")
    ] = None,
    keep: Annotated[bool, typer.Option("--keep", help="Keep the scratch folder after a match.")] = False,
) -> None:
    """Rebuild the site stores from the committed inputs in a scratch folder and compare fingerprints.

    Nothing committed is written. Prints one line per store and exits 1 when a rebuilt store's
    fingerprint is not the one stores/FINGERPRINTS states, naming what differs; the scratch folder
    is then kept for a look.
    """
    folder = scratch or Path(tempfile.mkdtemp(prefix="barid-reproduce-"))
    wanted = list(stores or SITE_STORES)
    console.print(f"rebuilding {', '.join(wanted)} in {folder}", highlight=False, soft_wrap=True)
    started, failed = time.perf_counter(), 0
    try:
        for result in reproduce(
            wanted,
            folder,
            read_entries(),
            on_start=lambda sid: console.print(f"building {sid} ...", style="dim", highlight=False),
        ):
            took = _clock(result.seconds)
            if result.same:
                console.print(
                    f"same     {result.store_id:<20} {result.rebuilt.fingerprint}  built in {took}",
                    highlight=False,
                    soft_wrap=True,
                )
                continue
            failed += 1
            stated = result.expected.fingerprint if result.expected else "no line in stores/FINGERPRINTS"
            console.print(
                f"[red]DIFFERS[/]  {result.store_id:<20} {result.rebuilt.fingerprint}  built in {took}; "
                f"committed {stated}",
                highlight=False,
                soft_wrap=True,
            )
            for line in result.differences:
                console.print(f"         {line}", highlight=False, soft_wrap=True)
    except (FileExistsError, KeyError) as exc:
        console.print(f"[red]cannot reproduce:[/] {exc}")
        raise typer.Exit(code=2) from exc
    total = _clock(time.perf_counter() - started)
    if failed:
        console.print(
            f"{failed} of {len(wanted)} stores differ ({total}); the builds are in {folder}", highlight=False
        )
        raise typer.Exit(code=1)
    console.print(f"{len(wanted)} of {len(wanted)} stores reproduced from the committed inputs ({total})")
    if keep:
        console.print(f"the builds are in {folder}", highlight=False)
    elif scratch is None:
        shutil.rmtree(folder, ignore_errors=True)
