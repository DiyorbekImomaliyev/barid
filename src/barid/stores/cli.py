"""``barid stores``: build the registered stores, list the bundles, fingerprint and reproduce them,
serve one over HTTP and Bolt, and push the portfolio."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from barid.output import JsonOption, emit_json
from barid.stores import serve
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
def list_command(as_json: JsonOption = False) -> None:
    """Show every registered store and the size of its bundle, if built."""
    table = Table("id", "bundle", "size", "licence", "title")
    root = repo_root()
    rows: list[dict[str, object]] = []
    for spec in sorted(STORES.values(), key=lambda s: s.id):
        path = bundle_path(root, spec.id)
        size = f"{path.stat().st_size / 1e6:.2f} MB" if path.is_file() else "not built"
        table.add_row(spec.id, str(path.relative_to(root)), size, spec.licence, spec.title)
        rows.append(
            {
                "id": spec.id,
                "bundle": str(path.relative_to(root)),
                "bytes": path.stat().st_size if path.is_file() else None,
                "licence": spec.licence,
                "title": spec.title,
            }
        )
    if as_json:
        emit_json(rows)
        return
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


@app.command("serve")
def serve_command(
    store: Annotated[
        str, typer.Argument(help="A store id, a .rl bundle, or a folder store (served live).")
    ] = "qa-doh-portfolio",
    *,
    http: Annotated[int, typer.Option(help="HTTP Query API port.")] = serve.DEFAULT_HTTP_PORT,
    bolt: Annotated[int, typer.Option(help="Bolt port.")] = serve.DEFAULT_BOLT_PORT,
    timeout: Annotated[int, typer.Option(help="A statement's default budget, seconds.")] = serve.TIMEOUT_S,
    ceiling: Annotated[int, typer.Option(help="The most a request may ask for, seconds.")] = serve.CEILING_S,
    no_auth: Annotated[
        bool, typer.Option("--no-auth", help="Serve without a password (a local page polling it).")
    ] = False,
) -> None:
    """Serve a store read-only on 127.0.0.1 over the HTTP Query API and Bolt until Ctrl-C.

    A bundle is served as a snapshot, a folder store live (readers follow its writer). A fresh
    password is made for each run; every write is refused, and so is any statement over its
    budget.
    """
    try:
        path = serve.resolve_store(store, repo_root())
    except FileNotFoundError as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=2) from None
    serving = serve.Serving(path, http, bolt, timeout, ceiling)
    if no_auth:
        serving = replace(serving, password=None)
    _serve_until_stopped(serving)


def _serve_until_stopped(serving: serve.Serving) -> None:
    server = serve.Server(serving)
    try:
        server.start()
    except (RuntimeError, TimeoutError, ValueError) as error:
        console.print(f"[red]{error}[/]")
        raise typer.Exit(code=1) from None
    try:
        mode = "live (follows its writer)" if serving.live else "a snapshot taken now"
        console.print(f"[green]serving[/] {serving.store} read-only, {mode}")
        console.print(f"  HTTP Query API  POST {serving.query_url}")
        console.print(f"  Bolt            {serving.bolt}  (Neo4j Browser, cypher-shell, a driver)")
        if serving.password is None:
            console.print("  auth            none")
        else:
            console.print(f"  user            {serving.user}\n  password        {serving.password}")
        console.print(
            f"  budget          {serving.timeout_s} s a statement, at most {serving.ceiling_s} s on request; "
            "Ctrl-C stops"
        )
        user = "" if serving.password is None else f"-u {serving.user}:{serving.password} "
        statement = '{"statement": "MATCH (s:Site) RETURN s.id AS site, s.name AS name LIMIT 10"}'
        console.print(
            f"  try             curl -s {user}-H 'Content-Type: application/json' -d '{statement}' "
            f"{serving.query_url}",
            soft_wrap=True,
        )
        server.wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


@app.command("push")
def push_command(
    to: Annotated[
        Path,
        typer.Option(
            "--to",
            help="Credentials file (NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD), passed by path, never read.",
        ),
    ] = Path(".env.aura"),
    *,
    serve_on_failure: Annotated[
        bool, typer.Option(help="If Aura is not used, serve the same store locally until Ctrl-C.")
    ] = False,
) -> None:
    """Push the portfolio store to Neo4j Aura, read it back, and write reports/portfolio/.

    A connection error is retried three times over about ten minutes. The record says which ran:
    Aura (pushed and read back equal) or local (why not; the same store is served on 127.0.0.1).
    """
    from barid.stores import push  # noqa: PLC0415 - it reads the portfolio, which loads the savings maths

    root = repo_root()
    credentials = to if to.is_absolute() else root / to
    run = push.push_store(credentials, root=root, say=lambda line: console.print(f"  {line}"))
    push.write_console(root)
    record = run.record
    if run.ran == "aura":
        back = record["read_back"]
        console.print(
            f"[green]pushed[/] {record['store']} to Aura and read it back equal: "
            f"{sum(back['nodes'].values())} nodes, {sum(back['relationships'].values())} relationships"
        )
        console.print("  record: reports/portfolio/push.md; console queries: reports/portfolio/console.md")
        return
    console.print(f"[yellow]Aura not used[/]: {record['reason']}")
    console.print("  record: reports/portfolio/push.md (ran: local)")
    if serve_on_failure:
        _serve_until_stopped(serve.Serving(serve.resolve_store(str(record["store"]), root)))
    raise typer.Exit(code=1)
