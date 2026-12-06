"""``barid live``: publish the twin as a stream, run the live twin on it, and look at its state.

``barid live demo`` is the whole story offline: it writes the 2:07 a.m. scene to a replay file,
runs a fresh live twin on it, prints the card with the time it took, and exports the live store
so the browser shows the same card. No key, no broker.
"""

from __future__ import annotations

import json
import signal
from pathlib import Path
from types import FrameType
from typing import Annotated, Any

import relate
import typer
from rich.console import Console

from barid.agent import commands
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.ingest.derive import live_state
from barid.ingest.replay import ReplayFeed, ReplayWriter
from barid.ingest.segments import Segments
from barid.ingest.wire import Feed, Sink
from barid.live.applier import CommandQueue
from barid.live.service import LiveOptions, LiveRun, Summary
from barid.live.workspace import Workspace, WorkspaceError
from barid.obs import TIMED_OUT
from barid.output import JsonOption, emit_json
from barid.paths import repo_root
from barid.store import open_store, run
from barid.twin.publish import LECTURE_HALL_NIGHT, SCENES, Scene, payloads, publish, window_readings

app = typer.Typer(
    no_args_is_help=True, add_completion=False, help="The live twin: publish, ingest, derive, apply."
)
console = Console()

TIMEOUT_EXIT = 7
"""Exit code of a read that hit its statement timeout (failure F18)."""

_SceneOpt = Annotated[str, typer.Option(help=f"Scene to publish: {', '.join(SCENES)}.")]
_ReplayOpt = Annotated[Path | None, typer.Option(help="Replay file (JSON Lines) to write or read.")]
_MqttOpt = Annotated[str | None, typer.Option(help="MQTT broker, host:port (QoS 1, persistent session).")]
_SpeedOpt = Annotated[
    float, typer.Option(help="Event seconds per wall second (3600: an hour a second); 0: no pacing.")
]
_WorkOpt = Annotated[Path | None, typer.Option(help="Working folder [default: stores/work/live/<store>].")]


def _scene(name: str) -> Scene:
    found = SCENES.get(name)
    if found is None:
        console.print(f"[red]unknown scene {name!r}[/]; known: {', '.join(SCENES)}")
        raise typer.Exit(2)
    return found


def _sink(scene: Scene, replay: Path | None, mqtt: str | None) -> Sink:
    if (replay is None) == (mqtt is None):
        console.print("[red]give exactly one of --replay and --mqtt[/]")
        raise typer.Exit(2)
    if replay is not None:
        header = {"scene": scene.id, "title": scene.title, "store": scene.store, "simulated": True}
        return ReplayWriter(replay, header | {"note": scene.note})
    from barid.ingest.mqtt import MqttSink  # noqa: PLC0415 - the MQTT client is the optional `live` extra

    return MqttSink(str(mqtt))


@app.command("publish")
def publish_command(
    *,
    scene: _SceneOpt = LECTURE_HALL_NIGHT.id,
    replay: _ReplayOpt = None,
    mqtt: _MqttOpt = None,
    speed: _SpeedOpt = 0.0,
    series: Annotated[Path | None, typer.Option(help="Series folder [default: the scene's twin].")] = None,
) -> None:
    """Publish a scene's window of the twin's readings, to a broker or a replay file."""
    chosen = _scene(scene)
    folder = series or repo_root() / "stores" / "timeseries" / chosen.store
    frame = window_readings(folder, chosen.start, chosen.end, scene=chosen)
    sink = _sink(chosen, replay, mqtt)
    try:
        done = publish(payloads(frame, chosen.site), sink, speed=speed)
    finally:
        sink.close()
    console.print(f"published {done.messages} readings, {done.first} to {done.last}, in {done.wall_s:g} s")


def _feed(space: Workspace, replay: Path | None, mqtt: str | None, speed: float, site: str) -> Feed:
    if (replay is None) == (mqtt is None):
        console.print("[red]give exactly one of --replay and --mqtt[/]")
        raise typer.Exit(2)
    if replay is not None:
        return ReplayFeed(replay, speed=speed, after=_resume_after(space, replay))
    from barid.ingest.mqtt import MqttFeed  # noqa: PLC0415 - the MQTT client is the optional `live` extra

    return MqttFeed(str(mqtt), site)


def _resume_after(space: Workspace, replay: Path) -> int | None:
    """The replay line the durable segments of an earlier run on this file reach (none when fresh)."""
    return Segments(space.segments, tz="UTC").position(f"replay {replay.name}")


def _site(db: relate.Connection) -> str:
    rows = db.execute("MATCH (s:Site) RETURN s.id AS id ORDER BY id LIMIT 1").fetchall()
    return str(rows[0]["id"]) if rows else ""


def live_run(space: Workspace, feed: Feed, *, options: LiveOptions | None = None) -> Summary:
    """Run until the feed ends (or goes quiet, or a signal stops it), then close the store."""
    runner = LiveRun(space, feed, options=options)

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        runner.stop()

    previous = {sig: signal.signal(sig, _stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        return runner.run()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        runner.close()


@app.command("run")
def run_command(
    *,
    store: Annotated[
        str, typer.Option(help="Committed store the live twin starts from.")
    ] = LECTURE_HALL_NIGHT.live_store,
    work: _WorkOpt = None,
    fresh: Annotated[bool, typer.Option(help="Start again from the committed store.")] = False,
    replay: _ReplayOpt = None,
    mqtt: _MqttOpt = None,
    speed: _SpeedOpt = 0.0,
    idle_exit: Annotated[
        float | None, typer.Option(help="Stop after this many seconds with no message.")
    ] = None,
    export: Annotated[
        Path | None, typer.Option(help="Export the live store as a browser bundle here when the run ends.")
    ] = None,
) -> None:
    """Ingest a stream into the live store, derive findings and cards, and apply queued commands."""
    space = Workspace.create(work or Workspace.default_root(store), store, fresh=fresh)
    db = open_store(space.store, read_only=True)
    site = _site(db)
    db.close()
    summary = live_run(
        space, _feed(space, replay, mqtt, speed, site), options=LiveOptions(idle_exit_s=idle_exit)
    )
    _print_summary(space, summary)
    if export is not None:
        held = _export(space, export, {c.card for c in summary.cards})
        console.print(
            f"exported {space.store} to {export}; cards of this run in it: {', '.join(held) or 'none'}"
        )


def _export(space: Workspace, out: Path, cards: set[str]) -> list[str]:
    from barid.export.bundle import export_store  # noqa: PLC0415 - only an export needs it

    export_store(space.store, out)
    return _bundle_cards(out, cards)


def _print_summary(space: Workspace, summary: Summary) -> None:
    console.print(
        f"[bold]{summary.source}[/] into {space.store}: {summary.readings} readings, "
        f"{summary.duplicates} duplicates, {summary.rejects} rejected, {summary.late} late, "
        f"{summary.revisions} revised windows, {summary.commands} commands applied "
        f"({summary.commands_refused} refused); watermark {summary.watermark}, "
        f"derived to {summary.derived_to}, {summary.derives} derive(s), {summary.wall_s:g} s"
    )
    for card in summary.cards:
        latency = "" if card.latency_s is None else f", {card.latency_s:.1f} s after its first message"
        console.print(f"  card {card.card} (first seen {card.first_seen}){latency}", soft_wrap=True)


@app.command("command")
def command_command(
    file: Annotated[Path, typer.Argument(help="A command JSON file (queries/contract/command.schema.json).")],
    *,
    store: Annotated[
        str, typer.Option(help="The live store's committed id.")
    ] = LECTURE_HALL_NIGHT.live_store,
    work: _WorkOpt = None,
) -> None:
    """Apply a command to the live store, or queue it for the running live twin when it holds the store."""
    space = Workspace.open(work or Workspace.default_root(store))
    data: dict[str, Any] = json.loads(file.read_text())
    command = commands.parse(data)
    try:
        db = open_store(space.store, schema=False)
    except relate.OperationalError as exc:
        if "storage locked" not in str(exc):
            raise
        queued = CommandQueue(space.commands).enqueue(command.payload())
        console.print(f"the live twin holds the store; queued {command.id} as {queued.name}")
        return
    try:
        if commands.recorded(db, command):
            console.print(f"{command.id} is already in the ledger; nothing to do")
            return
        applied = commands.apply(db, Catalog.load(QUERIES), command)
    except commands.CommandError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc
    finally:
        db.close()
    console.print(f"applied {command.id}: ledger event {applied.event.id}")


_STATUS = """
MATCH (s:Addressable)
WHERE (s:Point OR s:Meter) AND s.health IS NOT NULL
RETURN s.health AS health, count(s) AS streams
ORDER BY health
LIMIT 10
"""


@app.command("status")
def status_command(
    *,
    store: Annotated[
        str, typer.Option(help="The live store's committed id.")
    ] = LECTURE_HALL_NIGHT.live_store,
    work: _WorkOpt = None,
    stream: Annotated[str | None, typer.Option(help="Also show agent_stream_health for this id.")] = None,
    timeout: Annotated[float, typer.Option(help="Statement timeout in seconds for each read.")] = 5.0,
    as_json: JsonOption = False,
) -> None:
    """How far the live twin has got (LiveState) and how its streams are, read-only."""
    space = Workspace.open(work or Workspace.default_root(store))
    db = open_store(space.store, read_only=True)
    try:
        db.statement_timeout = timeout
        state = live_state(db, _site(db))
        if state is None:
            if as_json:
                emit_json({"state": None, "streams": [], "stream_health": []})
            else:
                console.print("no LiveState yet: the live twin has not committed")
            return
        health = [dict(row) for row in db.execute(_STATUS).fetchall()]
        detail: list[dict[str, Any]] = []
        if stream is not None:
            query = Catalog.load(QUERIES).get("agent_stream_health")
            detail = [
                dict(row)
                for row in run(db, query, {"id": stream, "limit": 50}, surface="cli", timeout_s=timeout)
            ]
        if as_json:
            emit_json({"state": state, "streams": health, "stream_health": detail})
            return
        console.print(json.dumps(state, indent=2, sort_keys=True, default=str))
        for row in health:
            console.print(f"{row['health']:<10} {row['streams']}")
        for row in detail:
            console.print(json.dumps(row, sort_keys=True, default=str))
    except relate.OperationalError as exc:
        if TIMED_OUT in str(exc):
            console.print(f"[red]query timed out after {timeout:g} s[/]")
            raise typer.Exit(TIMEOUT_EXIT) from exc
        raise
    finally:
        db.close()


@app.command("demo")
def demo_command(
    *,
    speed: _SpeedOpt = 3600.0,
    work: Annotated[
        Path | None, typer.Option(help="Working folder [default: stores/work/live/demo].")
    ] = None,
    export: Annotated[
        bool, typer.Option(help="Export the live store as a browser bundle afterwards.")
    ] = True,
) -> None:
    """The 2:07 a.m. scene end to end, offline: replay file, live twin, card, browser bundle."""
    scene = LECTURE_HALL_NIGHT
    root = work or repo_root() / "stores" / "work" / "live" / "demo"
    replay = root / "replay" / f"{scene.id}.jsonl"
    frame = window_readings(
        repo_root() / "stores" / "timeseries" / scene.store, scene.start, scene.end, scene=scene
    )
    writer = ReplayWriter(
        replay, {"scene": scene.id, "title": scene.title, "store": scene.store, "simulated": True}
    )
    try:
        published = publish(payloads(frame, scene.site), writer)
    finally:
        writer.close()
    console.print(f"[bold]{scene.title}[/]\n{scene.note}")
    console.print(f"1. wrote {published.messages} messages to {replay.relative_to(root.parent)}")
    try:
        space = Workspace.create(root / "twin", scene.live_store, fresh=True)
    except WorkspaceError as exc:
        console.print(f"[red]{exc}[/]")
        raise typer.Exit(1) from exc
    console.print(f"2. copied {scene.live_store} to a live store; replaying at {speed:g}x event time")
    summary = live_run(space, ReplayFeed(replay, speed=speed))
    _print_summary(space, summary)
    wanted = {f"C-{finding}" for finding in scene.expect}
    shown = [c for c in summary.cards if c.card in wanted]
    for card in shown:
        latency = "n/a" if card.latency_s is None else f"{card.latency_s:.1f} s"
        first = f"its first reading ({card.first_seen})"
        console.print(f"3. [green]card {card.card}[/] posted {latency} after {first} arrived", soft_wrap=True)
    if not shown:
        console.print(f"[red]the scene's card {', '.join(sorted(wanted))} was not posted[/]")
        raise typer.Exit(1)
    if export:
        out = root / "bundle" / scene.live_store
        held = _export(space, out, wanted)
        shown_held = ", ".join(held) or "card missing"
        console.print(f"4. exported the live store to {out.relative_to(root.parent)}: {shown_held}")
        if not held:
            raise typer.Exit(1)


def _bundle_cards(bundle: Path, wanted: set[str]) -> list[str]:
    held: list[str] = []
    with (bundle / "nodes.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            node = json.loads(line)
            if node.get("id") in wanted and "InboxItem" in node.get("labels", ()):
                held.append(str(node["id"]))
    return sorted(held)
