"""Onboard a building in one command, through Relate extensions: a Brick model, or a hotel's PMS feed.

``barid onboard brick MODEL.ttl`` maps a Brick model onto Barid's graph type (the mapper
``barid twin brick-export`` runs), creates a Barid store, and loads the model into it with
``relate run brick-import``. ``barid onboard hotel ROOMS.csv [--events EVENTS.csv]`` loads a
property-management system's room-status feed into a copy of the hotel's store with
``relate run hotel-import``. With no file, each loads the small sample that ships beside its
extension, so the command works with nothing downloaded.

Each run checks the extension (``relate extension check``) and installs it from the repository
into a private config folder that lives only for the run, so the user's own extensions are never
touched. The Relate host owns the store and runs the whole import as one transaction under the
store's graph type, which checks every node and relationship as it is written: a model or feed
it refuses leaves the store as it was. Then every store check in ``queries/checks`` runs on the
result, and the command prints what was loaded and the extension's queries to try.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import relate
import typer
from rich.console import Console

from barid.catalog import Catalog
from barid.paths import bundle_path, repo_root
from barid.schema import SCHEMA_VERSION, Label
from barid.store import open_store, relate_cli

__all__ = [
    "BRICK_SAMPLE",
    "EXTENSIONS",
    "HOTEL_EVENTS",
    "HOTEL_ROOMS",
    "OnboardError",
    "Onboarding",
    "app",
    "onboard_brick",
    "onboard_hotel",
    "run_extension",
]

EXTENSIONS = repo_root() / "extensions"
BRICK_SAMPLE = EXTENSIONS / "brick-import" / "samples" / "teaching-annex.ttl"
"""A fictional two-storey teaching annex, written for Barid (Apache-2.0)."""
HOTEL_ROOMS = EXTENSIONS / "hotel-import" / "samples" / "rooms.csv"
HOTEL_EVENTS = EXTENSIONS / "hotel-import" / "samples" / "events.csv"
"""Invented PMS feeds, personal columns included, that continue the simulated hotel's nights."""
HOTEL_STORE = "qa-doh-hotel"
WORK = repo_root() / "stores" / "work" / "onboard"
"""Where onboarded stores go by default (ignored by git, like every working store)."""
QUERIES = repo_root() / "queries"
TURTLE = frozenset({".ttl", ".turtle"})


class OnboardError(RuntimeError):
    """The extension, the host or the graph type refused the import; the store is as it was."""


@dataclass
class Onboarding:
    """What one onboarding loaded and what the checks say about the result."""

    extension: str
    store: Path
    report: str
    """What ``relate run`` printed: the extension's summary and its queries to try."""
    loaded: Mapping[str, int]
    """Nodes by label: the building's (Brick), or the stays and bookings the store now holds (hotel)."""
    before: Mapping[str, int]
    """The same counts before the run."""
    checks: Mapping[str, int]
    """Violations per store check; zero means pass."""
    rules: Mapping[str, Sequence[str]] = field(default_factory=dict[str, Sequence[str]])
    """AHU fault rules and the imported AHUs they can run on (Brick only)."""
    unbound: Mapping[str, str] = field(default_factory=dict[str, str])
    """Why each AHU rule that binds nowhere cannot run (Brick only)."""


def run_extension(name: str, arguments: Sequence[str], store: Path) -> str:
    """``relate extension check``, ``install --from`` and ``run`` for a repository extension.

    The extension is installed into a config folder that exists only for this call
    (``XDG_CONFIG_HOME``), so nothing outside the store is changed. Returns ``relate run``'s output.
    """
    package = EXTENSIONS / name
    with tempfile.TemporaryDirectory(prefix="barid-relate-config-") as config:
        env = {**os.environ, "XDG_CONFIG_HOME": config, "DO_NOT_TRACK": "1", "RELATE_AGENT_MODE": "0"}
        steps = (
            ["extension", "check", str(package)],
            ["extension", "install", name, "--from", str(package)],
            ["run", name, *arguments, "-d", str(store)],
        )
        output = ""
        for step in steps:
            done = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [relate_cli(), "--no-agent-mode", *step], capture_output=True, text=True, env=env, check=False
            )
            if done.returncode != 0:
                said = " ".join((done.stderr.strip() or done.stdout.strip()).splitlines()[-3:])
                command = f"run {name}" if step[0] == "run" else f"{step[0]} {step[1]} {name}"
                msg = f"relate {command} exited {done.returncode}, nothing written: {said}"
                raise OnboardError(msg)
            output = done.stdout
    return output.rstrip()


def _writable(store: Path) -> Path:
    """``store``, unless it is a committed bundle under ``stores/``, which is never written."""
    committed = (repo_root() / "stores").resolve()
    target = store.resolve()
    if target.is_relative_to(committed) and not target.is_relative_to(committed / "work"):
        msg = f"{store} is a committed store and is never written; load into a copy (or omit --store)"
        raise OnboardError(msg)
    return store


def _counts(db: relate.Connection, statement: str, **params: object) -> dict[str, int]:
    return {str(r["label"]): int(r["n"]) for r in db.execute(statement, params).fetchall()}


def _checks(db: relate.Connection) -> dict[str, int]:
    return {q.id: len(db.execute(q.statement).fetchall()) for q in Catalog.load(QUERIES).of_kind("checks")}


_BUILDING_NODES = (
    f"MATCH (n:{Label.ADDRESSABLE}) WHERE n.building = $building "
    "RETURN n.primary_label AS label, count(*) AS n ORDER BY n DESC, label"
)
_HOTEL_NODES = (
    f"MATCH (n) WHERE n:{Label.ROOM_STAY} OR n:{Label.EVENT} "
    "RETURN n.primary_label AS label, count(*) AS n ORDER BY label"
)


def onboard_brick(model: Path, *, building: str | None = None, store: Path | None = None) -> Onboarding:
    """Load a Brick model (Turtle or ``barid-brick-graph/1`` JSON) into a Barid store via ``brick-import``."""
    from barid.fdd.roles import evaluable_ahus, unbound_reasons  # noqa: PLC0415 - rdflib-heavy, load on use
    from barid.twin.brick import map_model, parse, to_interchange  # noqa: PLC0415

    if not model.is_file():
        msg = f"{model} is not a file"
        raise OnboardError(msg)
    if model.suffix.lower() in TURTLE:
        building = building or model.stem
        text = model.read_text(encoding="utf-8")
        document = to_interchange(map_model(parse(text), building), source=model.name, text=text)
    else:
        try:
            document = json.loads(model.read_bytes())
        except ValueError as err:
            msg = f"{model} is neither Turtle nor a barid-brick-graph/1 JSON document: {err}"
            raise OnboardError(msg) from None
        building = building or str(document.get("building") or model.stem)
    target = _writable(store or WORK / building.replace(":", "_"))
    db = open_store(target)  # a Barid store: the graph type keys every id and types what it declares
    try:
        before = _counts(db, _BUILDING_NODES, building=building)
    finally:
        db.close()
    with tempfile.TemporaryDirectory(prefix="barid-onboard-") as scratch:
        mapped = Path(scratch) / f"{model.stem}.json"
        mapped.write_text(json.dumps(document), encoding="utf-8")
        report = run_extension("brick-import", [str(mapped)], target)
    db = open_store(target, read_only=True)
    try:
        loaded = _counts(db, _BUILDING_NODES, building=building)
        rules = {rule: sorted(ahus) for rule, ahus in evaluable_ahus(db).items()}
        unbound = unbound_reasons(db, [rule for rule, ahus in rules.items() if not ahus])
        checks = _checks(db)
    finally:
        db.close()
    return Onboarding("brick-import", target, report, loaded, before, checks, rules, unbound)


def onboard_hotel(
    rooms: Path, *, events: Path | None = None, building: str | None = None, store: Path | None = None
) -> Onboarding:
    """Load a PMS room-status feed (and function-space bookings) into a hotel store through ``hotel-import``.

    Without ``store`` the feed goes into a copy of the committed hotel store under ``stores/work/``,
    made once and reused, so a second run shows the import changes nothing.
    """
    for feed in (rooms, events):
        if feed is not None and not feed.is_file():
            msg = f"{feed} is not a file"
            raise OnboardError(msg)
    target = _writable(store or WORK / f"{HOTEL_STORE}.rl")
    if not target.exists():
        bundle = bundle_path(repo_root(), HOTEL_STORE)
        if not bundle.is_file():
            msg = f"no store to load into: {bundle} is not built; pass --store"
            raise OnboardError(msg)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bundle, target)  # a committed store is never opened writable
    arguments = [str(rooms)]
    arguments += ["--events", str(events)] if events else []
    arguments += ["--building", building] if building else []
    db = open_store(target, read_only=True)
    try:
        before = _counts(db, _HOTEL_NODES)
    finally:
        db.close()
    report = run_extension("hotel-import", arguments, target)
    db = open_store(target, read_only=True)
    try:
        loaded = _counts(db, _HOTEL_NODES)
        checks = _checks(db)
    finally:
        db.close()
    return Onboarding("hotel-import", target, report, loaded, before, checks)


# --------------------------------------------------------------------------- the commands

app = typer.Typer(no_args_is_help=True, add_completion=False)
console = Console()


def _show(result: Onboarding) -> None:
    failed = {check: n for check, n in result.checks.items() if n}
    console.print(f"[bold]relate run {result.extension}[/] into {result.store}")
    console.print(result.report, soft_wrap=True)
    counts = []
    for label, n in result.loaded.items():
        added = n - result.before.get(label, 0)
        counts.append(f"{label} {n}" + (f" ({added:+d})" if result.before and added else ""))
    console.print("In the store now: " + ", ".join(counts))
    console.print(
        f"Graph type {SCHEMA_VERSION}: the host wrote the run as one transaction under the store's "
        "graph type, which keys every id and types every declared property."
    )
    passed = len(result.checks) - len(failed)
    console.print(
        f"Store checks: {passed} of {len(result.checks)} pass"
        + ("" if not failed else "; " + ", ".join(f"{c} {n} violation(s)" for c, n in failed.items()))
    )
    if result.rules:
        bound = {rule: ahus for rule, ahus in result.rules.items() if ahus}
        console.print(f"AHU fault rules that can run here: {len(bound)} of {len(result.rules)}")
        for rule, reason in sorted(result.unbound.items()):
            console.print(f"  {rule}: {reason}")
    console.print(f"Query it: relate --database {result.store} --read-only '<a query above>'")
    if failed:
        raise typer.Exit(1)


@app.command("brick")
def brick_command(
    model: Annotated[
        Path, typer.Argument(help="A Brick model: Turtle, or JSON from `barid twin brick-export`.")
    ] = BRICK_SAMPLE,
    building: Annotated[str | None, typer.Option(help="Building id (default: the file's name).")] = None,
    store: Annotated[
        Path | None, typer.Option(help="Store to load into (default: stores/work/onboard/<building>).")
    ] = None,
) -> None:
    """Load a Brick model into a Barid store with the brick-import extension (default: the sample annex)."""
    try:
        result = onboard_brick(model, building=building, store=store)
    except (OnboardError, OSError, relate.Error) as err:
        console.print(f"[red]onboard brick:[/] {err}")
        raise typer.Exit(1) from None
    _show(result)


@app.command("hotel")
def hotel_command(
    rooms: Annotated[Path, typer.Argument(help="The nightly room-status feed (CSV or JSON).")] = HOTEL_ROOMS,
    events: Annotated[
        Path | None,
        typer.Option(help="The function-space bookings feed (default with the sample rooms feed)."),
    ] = None,
    building: Annotated[
        str | None, typer.Option(help="The hotel's building id (default: the store's one).")
    ] = None,
    store: Annotated[
        Path | None,
        typer.Option(help="Hotel store to load into (default: a copy of stores/qa-doh-hotel.rl)."),
    ] = None,
) -> None:
    """Load a hotel's PMS feed into a hotel store with the hotel-import extension (default: the samples)."""
    if events is None and rooms == HOTEL_ROOMS:
        events = HOTEL_EVENTS
    try:
        result = onboard_hotel(rooms, events=events, building=building, store=store)
    except (OnboardError, OSError, relate.Error) as err:
        console.print(f"[red]onboard hotel:[/] {err}")
        raise typer.Exit(1) from None
    _show(result)
