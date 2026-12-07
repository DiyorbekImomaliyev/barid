"""The ``barid`` command-line interface.

Subcommands are grouped by stage of the pipeline; ``barid -h`` reads as a table of contents for
the project. Each stage's command group is loaded only when it is used: a stage pulls in the
machine-learning, solar and agent libraries, and ``barid --version`` or ``barid -h`` should not
wait for them. The stage table below gives each group's one-line summary for the listing.
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, NoReturn

import typer
import typer.main
from rich.console import Console
from typer.core import TyperGroup

from barid import __version__
from barid.catalog import Catalog
from barid.errors import BaridError, MissingError, debug_enabled
from barid.output import JsonOption, emit_json
from barid.schema import SCHEMA_VERSION
from barid.store import open_store

if TYPE_CHECKING:
    from barid.live.whatif_view import Site

console = Console()

REPO_ROOT = Path(__file__).resolve().parents[2]
QUERIES = REPO_ROOT / "queries"

# Stage groups, in pipeline order: name -> (module, attribute, one-line summary). The attribute is a
# Typer app (a group) or a command function (one command); it is imported when the command is
# used, never to draw a listing. A new command is one line here, for example
#   "notebook": ("barid.export.notebook", "notebook_command", "One-line summary."),
_STAGES: dict[str, tuple[str, str, str]] = {
    "data": ("barid.data.cli", "app", "Download and verify the public datasets."),
    "twin": ("barid.twin.cli", "app", "Build building twins from Brick models and the Doha campus."),
    "stores": ("barid.stores.cli", "app", "Build Relate stores and package them as .rl bundles."),
    "fdd": ("barid.fdd.cli", "app", "Run and evaluate the fault-detection rules."),
    "mv": ("barid.mv.cli", "app", "Measurement and verification of savings."),
    "federated": ("barid.federated.cli", "app", "Federated forecasting across building stores."),
    "agent": ("barid.agent.cli", "app", "The diagnostic agent: live, replay and evaluation."),
    "export": ("barid.export.cli", "app", "Export stores for the browser explorer."),
    "live": (
        "barid.live.cli",
        "app",
        "The live twin: publish readings, ingest them, derive cards, apply commands.",
    ),
    "inbox": ("barid.agent.cli", "inbox_app", "The inbox: list the cards, preview and apply commands."),
    "audit": (
        "barid.agent.cli",
        "audit_app",
        "Verify the hash-chained ledger; refresh the decisions clone.",
    ),
    "notebook": (
        "barid.export.notebook",
        "notebook_command",
        "Write a field notebook per building: an Obsidian vault, by Relate's Markdown codec.",
    ),
    "notebook-import": (
        "barid.export.notebook",
        "import_command",
        "Read technicians' notes back from a field notebook into a store.",
    ),
    "onboard": (
        "barid.stores.onboard",
        "app",
        "Load a building in one command, through Relate extensions.",
    ),
}

# The optional extra that provides each library a stage may import, for the "not installed" message.
_EXTRA_OF_MODULE = {
    "lightgbm": "ml",
    "sklearn": "ml",
    "scipy": "ml",
    "pvlib": "domain",
    "adhanpy": "domain",
    "claude_agent_sdk": "agent",
    "paho": "live",
}

_FOOTER = (
    "Exit codes: 0 ok, 1 a check failed, 2 usage, 3 missing data, store or credentials, "
    "4 refused (a paid call not agreed to, or an unsafe request). "
    "Add --json where a command prints a table. BARID_DEBUG=1 shows tracebacks."
)


class _LazyStage(TyperGroup):
    """A stand-in listed in ``barid -h``; the stage's real group is imported when it is invoked."""

    def __init__(self, name: str, module: str, attr: str, summary: str) -> None:
        super().__init__(name=name, help=summary, short_help=summary)
        self.module, self.attr, self.summary = module, attr, summary

    def load(self) -> Any:
        """Import the target: a Typer app becomes a group, a plain function becomes one command."""
        sub = getattr(importlib.import_module(self.module), self.attr)
        if isinstance(sub, typer.Typer):
            group = typer.main.get_group(sub)
        else:
            single = typer.Typer(add_completion=False, context_settings=app.info.context_settings)
            single.command(self.name)(sub)
            group = typer.main.get_command(single)
        group.name = self.name
        group.help = group.help or self.summary
        group.short_help = group.short_help or self.summary
        from barid.cli_examples import apply_examples  # noqa: PLC0415 - only needed once a stage loads

        apply_examples(group, f"barid {self.name}")
        return group

    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: Any = None,
        **extra: Any,
    ) -> Any:
        return self.load().make_context(info_name, args, parent=parent, **extra)


class LazyGroup(TyperGroup):
    """The root group: lists every stage from the table, imports one only when it is invoked."""

    def __init__(self, **attrs: Any) -> None:
        super().__init__(**attrs)
        for name, (module, attr, summary) in _STAGES.items():
            self.commands.setdefault(name, _LazyStage(name, module, attr, summary))

    def main(self, *args: Any, **kwargs: Any) -> Any:
        """Run the command; a failure becomes three lines and an exit code, never a traceback."""
        try:
            return super().main(*args, **kwargs)
        except (KeyboardInterrupt, SystemExit, typer.Exit, typer.Abort):
            raise
        except BaridError as err:
            if debug_enabled():
                raise
            _exit_with(err)
        except ModuleNotFoundError as err:
            if debug_enabled():
                raise
            _exit_with(_missing_module(err))
        except Exception as err:
            # Click's own errors (usage, bad parameter) already know how to print themselves.
            if debug_enabled() or type(err).__module__.split(".")[0] in {"click", "typer"}:
                raise
            first = str(err).splitlines()[0] if str(err) else "no message"
            _exit_with(
                BaridError(
                    f"{type(err).__name__}: {first}",
                    "the command hit a case it does not handle",
                    "run it again with BARID_DEBUG=1 for the traceback, and report it",
                )
            )


def _exit_with(err: BaridError) -> NoReturn:
    err.show()
    raise SystemExit(err.exit_code)


def _missing_module(err: ModuleNotFoundError) -> BaridError:
    top = (err.name or "").split(".")[0]
    extra = _EXTRA_OF_MODULE.get(top)
    if extra is None:
        return BaridError(
            f"the module {err.name!r} is not installed",
            "the environment is missing a dependency of this command",
            "run `uv sync` in the repository, then try again",
        )
    return MissingError(
        f"this command needs the {extra!r} extra ({err.name} is not installed)",
        "the command's libraries are optional and install separately",
        f"run `uv sync --extra {extra}` (or `uv run --extra {extra} barid ...`), then try again",
    )


def _relate_versions() -> dict[str, str | None]:
    """The Relate Python engine and the ``relate`` CLI; ``None`` when absent."""
    try:
        engine: str | None = dist_version("relate-db")
    except PackageNotFoundError:
        engine = None
    cli: str | None = None
    found = os.environ.get("RELATE_BIN") or shutil.which("relate")
    if found:
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [found, "--no-agent-mode", "--version"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
                env={**os.environ, "DO_NOT_TRACK": "1"},
            )
            cli = (done.stdout.splitlines() or [""])[0].removeprefix("Relate ").strip() or None
        except (OSError, subprocess.TimeoutExpired):
            cli = None
    return {"relate_engine": engine, "relate_cli": cli}


def _version_payload() -> dict[str, Any]:
    return {"barid": __version__, "schema": SCHEMA_VERSION, **_relate_versions()}


def _show_version(value: bool) -> None:
    if not value:
        return
    info = _version_payload()
    typer.echo(f"barid {info['barid']} (schema {info['schema']})")
    typer.echo(
        f"relate engine {info['relate_engine'] or 'not installed'}, "
        f"relate CLI {info['relate_cli'] or 'not found (run scripts/install-relate.sh)'}"
    )
    raise typer.Exit


app = typer.Typer(
    cls=LazyGroup,
    name="barid",
    help="A graph twin of building cooling for hot climates, built on Relate.",
    epilog=_FOOTER,
    no_args_is_help=True,
    add_completion=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)


@app.callback()
def main(
    version_flag: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Print the Barid, schema, Relate engine and Relate CLI versions, then exit.",
            callback=_show_version,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """A graph twin of building cooling for hot climates, built on Relate."""


@app.command(epilog="Example: barid demo")
def demo() -> None:
    """Replay the flagship agent session against the committed campus store (offline, no API key)."""
    try:
        agent_cli = importlib.import_module("barid.agent.cli")
    except ModuleNotFoundError as err:
        console.print("[red]the demo needs the agent extra:[/] uv sync --extra agent")
        raise typer.Exit(1) from err
    agent_cli.demo_command(store=None)


@app.command(epilog="Example: barid version --json")
def version(as_json: JsonOption = False) -> None:
    """Print the Barid and schema versions."""
    if as_json:
        emit_json(_version_payload())
        return
    console.print(f"barid {__version__} (schema {SCHEMA_VERSION})")


@app.command(epilog="Example: barid init stores/work/my-store")
def init(store: Annotated[Path, typer.Argument(help="Folder store to create or update.")]) -> None:
    """Create a store (if needed) and apply the Barid schema to it."""
    db = open_store(store)
    db.close()
    console.print(f"[green]schema {SCHEMA_VERSION} applied[/] to {store}")


@app.command(epilog="Example: barid catalog --kind checks --json")
def catalog(
    kind: Annotated[str | None, typer.Option(help="Only show one kind: catalog, rules or checks.")] = None,
    as_json: JsonOption = False,
) -> None:
    """List the query catalogue."""
    entries = Catalog.load(QUERIES)
    shown = [q for q in sorted(entries, key=lambda q: (q.kind, q.id)) if not kind or q.kind == kind]
    if as_json:
        emit_json([{"kind": q.kind, "id": q.id, "title": q.title} for q in shown])
        return
    for query in shown:
        console.print(f"[bold]{query.kind}/{query.id}[/]  {query.title}")


@app.command(epilog="Example: barid whatif I3 --site hotel")
def whatif(
    target: Annotated[
        str | None,
        typer.Argument(
            help="Card, work order (WO-...), intervention (I1) or decision id; every preview the "
            "store holds when left out."
        ),
    ] = None,
    *,
    site: Annotated[
        str | None, typer.Option(help="campus or hotel; by default the store that holds the target.")
    ] = None,
    store: Annotated[
        Path | None, typer.Option(help="Store to read; the site's committed store by default.")
    ] = None,
    as_json: JsonOption = False,
    recompute: Annotated[
        bool,
        typer.Option(
            "--recompute",
            help="Run the twin now and say whether it reproduces the preview stored at build.",
        ),
    ] = False,
    cache: Annotated[
        bool, typer.Option(help="When the twin runs, reuse previews cached under data/processed/whatif.")
    ] = True,
    report: Annotated[
        bool, typer.Option(help="Write reports/whatif/ for both committed stores (no target).")
    ] = False,
) -> None:
    """Preview a fix on the twin before approving it: kWh with a range, comfort, the guard's verdict.

    Prints the preview the store build wrote, at once; the twin runs only with --recompute, or when
    the store holds no preview of the target. A twin preview is a simulation, not a measured
    saving. The store is only read.
    """
    from barid.live import whatif_view as view  # noqa: PLC0415 - loaded only for this command

    if report:
        from barid.live import whatif as preview  # noqa: PLC0415 - the twin is slow to import
        from barid.live.whatif_report import REPORT, write_whatif_report  # noqa: PLC0415 - as above

        if target or site or store or recompute:
            console.print("[red]--report covers every open card of both committed stores: give no target.[/]")
            raise typer.Exit(2)
        write_whatif_report(REPO_ROOT, cache_dir=REPO_ROOT / preview.CACHE if cache else None)
        console.print(f"Wrote {REPORT.with_suffix('.md')} and {REPORT.name}")
        return
    try:
        sites: list[view.Site] = [view.as_site(site)] if site else list(view.STORES)
    except ValueError as err:
        console.print(f"[red]{err}[/]")
        raise typer.Exit(2) from err
    stores: dict[view.Site, Path] = {
        name: store or REPO_ROOT / "stores" / view.STORES[name] for name in sites
    }
    stored: dict[view.Site, list[dict[str, Any]]] = {}
    for name, path in stores.items():
        stored[name] = view.read_stored(path, REPO_ROOT, target)
        if stored[name] and target is not None and not recompute:
            break  # one store holds it: opening the next would only cost time
    if not recompute and any(stored.values()):
        held = {name: previews for name, previews in stored.items() if previews}
        if as_json:
            payload = [p for previews in held.values() for p in previews] if target else held
            emit_json(payload)
            return
        for name, previews in held.items():
            if target is None:
                console.print(view.summary(name, [(p, p["source"]) for p in previews]))
            else:
                for p in previews:
                    console.print(view.describe(p, source=p["source"]))
        return
    _whatif_recompute(target, stores, stored, as_json=as_json, cache=cache, recompute=recompute)


def _whatif_recompute(
    target: str | None,
    stores: dict[Site, Path],
    stored: dict[Site, list[dict[str, Any]]],
    *,
    as_json: bool,
    cache: bool,
    recompute: bool,
) -> None:
    """Run the twin for ``target`` on the first store that holds it, and set it beside what is stored."""
    from barid.live import whatif as preview  # noqa: PLC0415 - the twin is slow to import
    from barid.live import whatif_view as view  # noqa: PLC0415 - as above

    cache_dir = REPO_ROOT / preview.CACHE if cache and not recompute else None
    results: dict[str, list[dict[str, Any]]] = {}
    for name, path in stores.items():
        previewer = preview.StorePreviewer(name, path, root=REPO_ROOT, cache_dir=cache_dir)
        try:
            runs = previewer.runs(target)
        except LookupError as err:
            if target is not None and name == list(stores)[-1] and not results:
                console.print(f"[red]{err}[/]")
                raise typer.Exit(1) from err
            continue
        held = {p["target"]: p for p in stored.get(name, [])}
        rows: list[dict[str, Any]] = []
        for r in runs:
            source = "from the cache" if r.cached else f"computed now in {r.seconds:.1f} s"
            row = r.preview | {"seconds": round(r.seconds, 2), "cached": r.cached, "stored": False}
            if (before := held.get(r.preview["target"])) is not None:
                row["matches_stored"] = preview.compare_stored(r.preview, before)
                same = row["matches_stored"]
                source += (
                    f"; stored at build as of {before['as_of']}: inputs digest "
                    f"{'matches' if same['digest_matches'] else 'differs'}, figures "
                    f"{'match' if same['figures_match'] else 'differ in ' + ', '.join(same['differs'])}"
                )
            elif not recompute:
                source += "; the store holds no preview of it"
            row["source"] = source
            rows.append(row)
        results[name] = rows
        if target is not None:
            break
    if as_json:
        payload = [p for rows in results.values() for p in rows] if target else results
        emit_json(payload)
        return
    for name, rows in results.items():
        if target is None:
            console.print(view.summary(name, [(p, p["source"]) for p in rows]))
        else:
            for p in rows:
                console.print(view.describe(p, source=p["source"]))


@app.command("check-stores", epilog="Example: barid check-stores --json")
def check_stores(
    stores: Annotated[Path, typer.Option(help="Directory holding committed .rl bundles.")] = REPO_ROOT
    / "stores",
    as_json: JsonOption = False,
) -> None:
    """Run every queries/checks invariant against every committed store.

    A check returns the rows that violate it, so zero rows means pass. Exits 1 on any
    violation, which is what CI keys on.
    """
    checks = Catalog.load(QUERIES).of_kind("checks")
    bundles = sorted(stores.glob("*.rl"))
    if not bundles:
        if as_json:
            emit_json([])
        else:
            console.print(f"[yellow]no .rl bundles in {stores}; nothing to check[/]")
        return
    failures = 0
    results: list[dict[str, Any]] = []
    for bundle in bundles:
        db = open_store(bundle, read_only=True)
        for check in checks:
            violations = db.execute(check.statement).fetchall()
            results.append({"store": bundle.name, "check": check.id, "violations": len(violations)})
            if not as_json:
                status = "[green]pass[/]" if not violations else f"[red]{len(violations)} violation(s)[/]"
                console.print(f"{bundle.name:<32} {check.id:<36} {status}")
            failures += bool(violations)
        db.close()
    if as_json:
        emit_json(results)
    if failures:
        raise typer.Exit(code=1)


if __name__ == "__main__":  # pragma: no cover
    app()
