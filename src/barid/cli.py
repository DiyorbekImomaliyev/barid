"""The ``barid`` command-line interface.

Subcommands are grouped by stage of the pipeline; each stage module registers its own
Typer app here so ``barid --help`` reads as a table of contents for the project.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from barid import __version__
from barid.catalog import Catalog
from barid.export import notebook
from barid.schema import SCHEMA_VERSION
from barid.store import open_store
from barid.stores import onboard

app = typer.Typer(
    name="barid",
    help="A graph twin of building cooling for hot climates, built on Relate.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

REPO_ROOT = Path(__file__).resolve().parents[2]
QUERIES = REPO_ROOT / "queries"

# Stage modules, in pipeline order. Each exposes ``app: typer.Typer`` in ``<module>/cli.py``
# and is mounted as ``barid <name>``. Modules that are not present yet are skipped.
_STAGES: dict[str, str] = {
    "data": "Download and verify the public datasets.",
    "twin": "Build building twins from Brick models and the Doha campus.",
    "stores": "Build Relate stores and package them as .rl bundles.",
    "fdd": "Run and evaluate the fault-detection rules.",
    "mv": "Measurement and verification of savings.",
    "federated": "Federated forecasting across building stores.",
    "agent": "The diagnostic agent: live, replay and evaluation.",
    "export": "Export stores for the browser explorer.",
    "live": "The live twin: publish readings, ingest them, derive cards, apply commands.",
}


def _mount_stages() -> None:
    for name, summary in _STAGES.items():
        try:
            module = importlib.import_module(f"barid.{name}.cli")
        except ModuleNotFoundError as err:
            if err.name in {f"barid.{name}", f"barid.{name}.cli"}:
                continue
            raise
        app.add_typer(module.app, name=name, help=summary)


_mount_stages()


def _mount_everyday_groups() -> None:
    """``barid inbox`` and ``barid audit``: the agent's two everyday groups, at the top level too."""
    try:
        agent_cli = importlib.import_module("barid.agent.cli")
    except ModuleNotFoundError as err:
        if err.name in {"barid.agent", "barid.agent.cli"}:
            return
        raise
    app.add_typer(
        agent_cli.inbox_app, name="inbox", help="The inbox: list the cards, preview and apply commands."
    )
    app.add_typer(
        agent_cli.audit_app, name="audit", help="Verify the hash-chained ledger; refresh the decisions clone."
    )


_mount_everyday_groups()

app.command("notebook")(notebook.notebook_command)
app.command("notebook-import")(notebook.import_command)
app.add_typer(onboard.app, name="onboard", help="Load a building in one command, through Relate extensions.")


@app.command()
def demo() -> None:
    """Replay the flagship agent session against the committed campus store (offline, no API key)."""
    try:
        agent_cli = importlib.import_module("barid.agent.cli")
    except ModuleNotFoundError as err:
        console.print("[red]the demo needs the agent extra:[/] uv sync --extra agent")
        raise typer.Exit(1) from err
    agent_cli.demo_command(store=None)


@app.command()
def version() -> None:
    """Print the Barid and schema versions."""
    console.print(f"barid {__version__} (schema {SCHEMA_VERSION})")


@app.command()
def init(store: Annotated[Path, typer.Argument(help="Folder store to create or update.")]) -> None:
    """Create a store (if needed) and apply the Barid schema to it."""
    db = open_store(store)
    db.close()
    console.print(f"[green]schema {SCHEMA_VERSION} applied[/] to {store}")


@app.command()
def catalog(
    kind: Annotated[str | None, typer.Option(help="Only show one kind: catalog, rules or checks.")] = None,
) -> None:
    """List the query catalogue."""
    entries = Catalog.load(QUERIES)
    for query in sorted(entries, key=lambda q: (q.kind, q.id)):
        if kind and query.kind != kind:
            continue
        console.print(f"[bold]{query.kind}/{query.id}[/]  {query.title}")


@app.command("check-stores")
def check_stores(
    stores: Annotated[Path, typer.Option(help="Directory holding committed .rl bundles.")] = REPO_ROOT
    / "stores",
) -> None:
    """Run every queries/checks invariant against every committed store.

    A check returns the rows that violate it, so zero rows means pass. Exits 1 on any
    violation, which is what CI keys on.
    """
    checks = Catalog.load(QUERIES).of_kind("checks")
    bundles = sorted(stores.glob("*.rl"))
    if not bundles:
        console.print(f"[yellow]no .rl bundles in {stores}; nothing to check[/]")
        return
    failures = 0
    for bundle in bundles:
        db = open_store(bundle, read_only=True)
        for check in checks:
            violations = db.execute(check.statement).fetchall()
            status = "[green]pass[/]" if not violations else f"[red]{len(violations)} violation(s)[/]"
            console.print(f"{bundle.name:<32} {check.id:<36} {status}")
            failures += bool(violations)
        db.close()
    if failures:
        raise typer.Exit(code=1)


if __name__ == "__main__":  # pragma: no cover
    app()
