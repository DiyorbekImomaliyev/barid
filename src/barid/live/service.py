"""``barid live run``: ingest, derive and apply, on the live store's one writer thread.

Each turn of the loop:

1. **Ingest.** Messages from the feed pass the gate (:mod:`barid.ingest.gate`). Readings and
   commands wait in memory until the flush.
2. **Flush.** Dead letters, then the segment, each written durably; the segment commits the flush
   and records the feed position. Only then are the messages acknowledged, so a crash before it
   loses nothing: the broker (or the replay, from the recorded position) delivers them again and
   the gate drops what is already durable. Queued commands are written to the command queue.
3. **Commit.** Stream health and ``LiveState`` in one graph transaction.
4. **Derive.** When the watermark has passed a window, or a late reading reopened one, fault
   detection and the inbox run through the watermark (:mod:`barid.live.rules`), and
   ``LiveState.derived_to`` moves to it.
5. **Apply.** The command queue, in order, through :mod:`barid.agent.commands` (:mod:`barid.live.applier`).
6. **Notify.** A card the derive posted that needs a person has its notice written to the notices
   file and recorded before the ledger records the card; the webhook, when one is set, gets it
   once the derive has committed, from a thread of its own, and each outcome is recorded on a
   later turn (:mod:`barid.live.notices`). Nothing here waits on the network.

Restarting reads everything back from durable state: the segments rebuild the series, the
duplicate keys and the clock; the dead letters the counts; ``LiveState`` how far the graph was
derived; the notices still pending are sent again. Whatever the segments hold beyond it is
derived again.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import relate

from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.fdd.series import CHANGE_OF_VALUE
from barid.ingest.derive import (
    LiveCounts,
    StreamHealth,
    live_state,
    parse_stamp,
    stream_health,
    write_health,
    write_live_state,
)
from barid.ingest.gate import Gate, GateConfig, Gated, Stream
from barid.ingest.segments import DeadLetters, Segments, next_seq
from barid.ingest.wire import Delivery, Feed, Reading, command_topic
from barid.live.applier import Applier, CommandQueue
from barid.live.notices import Notices, Posted, Webhook
from barid.live.rules import Deriver, NewCard, Profile
from barid.live.series import LiveSeries, instant
from barid.live.workspace import Workspace
from barid.obs import log
from barid.schema import Label
from barid.store import open_store, transaction

__all__ = ["CardPosted", "LiveOptions", "LiveRun", "Summary"]

_SITE = f"MATCH (s:{Label.SITE}) RETURN s.id AS id, coalesce(s.tz, 'Asia/Qatar') AS tz ORDER BY id LIMIT 2"
_STREAMS = f"""
MATCH (s:{Label.ADDRESSABLE})
WHERE (s:{Label.POINT} AND s.stream_id IS NOT NULL) OR s:{Label.METER}
RETURN coalesce(s.stream_id, s.id) AS stream, s.id AS node,
       CASE WHEN s:{Label.METER} THEN 'meter' ELSE 'point' END AS kind, s.unit AS unit
ORDER BY stream
LIMIT 200000
"""


@dataclass(frozen=True, slots=True)
class LiveOptions:
    gate: GateConfig = field(default_factory=GateConfig)
    flush_messages: int = 5000
    flush_seconds: float = 0.25
    poll_seconds: float = 0.2
    idle_exit_s: float | None = None
    """Stop after this long with no message, as at the end of a replay: every window up to the
    clock closes and is derived (a broker feed never ends by itself)."""
    webhook: Webhook | None = None
    """Where notices are POSTed besides the notices file; None (the default) sends nothing out."""


@dataclass(frozen=True, slots=True)
class CardPosted:
    card: str
    finding: str
    first_seen: str | None
    latency_s: float | None
    """Wall seconds from the first message stamped at the finding's start to the card's commit."""


@dataclass(slots=True)
class Summary:
    source: str
    readings: int = 0
    duplicates: int = 0
    rejects: int = 0
    late: int = 0
    revisions: int = 0
    commands: int = 0
    commands_refused: int = 0
    watermark: str | None = None
    derived_to: str | None = None
    derives: int = 0
    cards: list[CardPosted] = field(default_factory=list[CardPosted])
    notices: list[Posted] = field(default_factory=list[Posted])
    wall_s: float = 0.0


class LiveRun:
    """One live run over a working folder, fed by one feed."""

    def __init__(
        self,
        space: Workspace,
        feed: Feed,
        *,
        options: LiveOptions | None = None,
        catalog: Catalog | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self.space, self.feed = space, feed
        self.options = options or LiveOptions()
        self._now = now
        self._stopping = False
        self.db = open_store(space.store, schema=False)
        try:
            self._start(catalog or Catalog.load(QUERIES))
        except BaseException:
            self.db.close()
            raise

    # --- start ----------------------------------------------------------------------------------

    def _start(self, catalog: Catalog) -> None:
        sites = self.db.execute(_SITE).fetchall()
        if len(sites) != 1:
            msg = f"the live store must have exactly one Site, not {len(sites)}"
            raise RuntimeError(msg)
        self.site, self.tz = str(sites[0]["id"]), str(sites[0]["tz"])
        self.segments = Segments(self.space.segments, tz=self.tz)
        self.rejects, self.late = DeadLetters(self.space.rejects), DeadLetters(self.space.late)
        self.segments.recover()
        committed = self.segments.committed()
        self.rejects.recover(committed)
        self.late.recover(committed)
        self.series = LiveSeries(self.space.series, tz=self.tz)
        intervals = self.series.intervals()
        held = _held_streams(self.space.series)
        streams = {
            str(r["stream"]): Stream(
                str(r["stream"]),
                str(r["node"]),
                str(r["kind"]),
                None if r["unit"] is None else str(r["unit"]),
                intervals.get(str(r["stream"]), dt.timedelta(hours=1)),
                held=str(r["stream"]) in held,
            )
            for r in self.db.execute(_STREAMS).fetchall()
        }
        last = {s: at for s, at in self.series.last_readings().items() if s in streams}
        state = live_state(self.db, self.site) or {}
        interval = min((s.interval for s in streams.values()), default=dt.timedelta(hours=1))
        self.live_from = _committed_end(self.space.series, self.tz) + interval
        stored = parse_stamp(state.get("watermark")) or self.live_from
        durable = self.segments.read()
        live_keys = set(
            zip(
                [str(s) for s in durable["stream_id"]],
                [instant(t) for t in pd.DatetimeIndex(durable["timestamp"])],
                strict=True,
            )
        )
        recent = self.series.keys_since(stored - self.options.gate.lateness - 2 * interval)
        self.gate = Gate(
            streams,
            site=self.site,
            watermark=stored,
            last=last,
            seen=live_keys | recent,
            letters=self.rejects.digests() | self.late.digests(),
            config=self.options.gate,
        )
        self._readings = len(durable)
        self._rejected = self.rejects.count()
        self._late = self.late.count()
        for node_state in stream_health(self.db).values():
            stream = next((s for s in streams.values() if s.node == node_state["node"]), None)
            if stream is not None:
                self.gate.restore(
                    stream.id,
                    health=str(node_state["health"]),
                    since=parse_stamp(node_state["since"]),
                    late=int(node_state["late"]),
                    rejects=int(node_state["rejects"]),
                )
        self.gate.counts.duplicates = int(state.get("duplicates") or 0)
        self.gate.counts.revisions = int(state.get("revisions") or 0)
        self.derived_to = parse_stamp(state.get("derived_to")) or self.live_from
        self.queue = CommandQueue(self.space.commands)
        self.applier = Applier(self.db, catalog, self.queue)
        self.applier.last_command = None if state.get("last_command") is None else str(state["last_command"])
        profile = Profile.of(self.space.store_id)
        self.notices = Notices(
            self.db,
            self.space.notices,
            tz=self.tz,
            live_from=self.live_from,
            home="tonight" if profile.by_cause else "today",
            hook=self.options.webhook,
            now=self._now,
        )
        self.notices.resume()
        self.deriver = Deriver(
            self.db,
            catalog,
            profile=profile,
            tz=self.tz,
            silent_hours=self.options.gate.silent * interval.total_seconds() / 3600,
            live_from=self.live_from,
            on_posted=self.notices.post,
        )
        self.deriver.seed(self.series.source(self.derived_to))
        self.position = self.segments.position(self.feed.describe()) if self.feed.ordered else None
        self._written: dict[str, StreamHealth] = {}
        self._arrivals: dict[dt.datetime, float] = {}
        self.summary = Summary(source=self.feed.describe())
        self._commit()
        log(
            "live.started",
            store=self.space.store_id,
            site=self.site,
            source=self.feed.describe(),
            watermark=self.gate.watermark.isoformat(),
            derived_to=self.derived_to.isoformat(),
            resume_after=self.position,
        )

    # --- the loop -------------------------------------------------------------------------------

    def stop(self) -> None:
        """Finish the turn in hand, flush and commit, then return (a signal handler calls this)."""
        self._stopping = True

    def run(self) -> Summary:
        started = time.monotonic()
        quiet_since = time.monotonic()
        pending: list[Delivery] = []
        pending_since = 0.0
        try:
            while not self._stopping:
                limit = max(1, self.options.flush_messages - len(pending))
                wait = 0.0 if pending else self.options.poll_seconds
                batch = self.feed.poll(wait, limit)
                now = time.monotonic()
                if batch:
                    if not pending:
                        pending_since = now
                    pending.extend(batch)
                    quiet_since = now
                full = len(pending) >= self.options.flush_messages
                if pending and (full or not batch or now - pending_since >= self.options.flush_seconds):
                    self._flush(pending)
                    pending = []
                idle = self.options.idle_exit_s
                quiet = idle is not None and not pending and now - quiet_since >= idle
                ended = (self.feed.exhausted or quiet) and not pending
                if ended:
                    self.gate.close()
                    self._commit()
                self._derive_if_due()
                self._apply()
                self.notices.settle()
                if ended:
                    break
            if pending:
                self._flush(pending)
                self._derive_if_due()
                self._apply()
            self.notices.close()
        except BaseException:
            self.notices.stop()
            raise
        finally:
            self.summary.wall_s = round(time.monotonic() - started, 3)
            self._fill_summary()
        return self.summary

    def close(self) -> None:
        self.notices.stop()
        self.feed.close()
        self.db.close()

    # --- flush and commit -----------------------------------------------------------------------

    def _flush(self, deliveries: Sequence[Delivery]) -> None:
        verdicts: list[Gated] = []
        commands: list[Delivery] = []
        for delivery in deliveries:
            if delivery.topic == command_topic(self.site):
                commands.append(delivery)
                continue
            gated = self.gate.check(delivery)
            verdicts.append(gated)
            if gated.verdict in ("accepted", "revised") and gated.reading is not None:
                at = gated.reading.at
                self._arrivals.setdefault(at, delivery.received)
        accepted = [
            g.reading for g in verdicts if g.verdict in ("accepted", "revised") and g.reading is not None
        ]
        seq = next_seq(self.space.segments, self.space.rejects, self.space.late)
        rejected = [g for g in verdicts if g.verdict == "rejected"]
        late = [g for g in verdicts if g.verdict == "late"]
        self.rejects.write(rejected, seq=seq)
        self.late.write(late, seq=seq)
        for command in commands:
            self.queue.enqueue(_command(command))
        source = ""
        if self.feed.ordered:
            source, reached = self.feed.describe(), max(d.token for d in deliveries)
            self.position = reached if self.position is None else max(self.position, reached)
        self.segments.write(accepted, seq=seq, position=self.position, source=source)
        self.feed.ack(deliveries)
        self.series.append(_long(accepted, self.tz))
        self._readings += len(accepted)
        self._rejected += len(rejected)
        self._late += len(late)
        self._commit()

    def _commit(self, *, derived_to: dt.datetime | None = None) -> None:
        rows = []
        for sid, (health, since, state) in self.gate.health().items():
            row = StreamHealth(
                self.gate.streams[sid].node, health, since, state.last, state.late, state.rejects
            )
            if self._written.get(sid) != row:
                rows.append((sid, row))
        with transaction(self.db):
            write_health(self.db, [row for _, row in rows], tz=self.tz)
            write_live_state(
                self.db,
                site=self.site,
                tz=self.tz,
                watermark=self.gate.watermark,
                clock=self.gate.clock,
                derived_to=derived_to or self.derived_to,
                counts=self._counts(),
                source=self.feed.describe(),
                store=self.space.store_id,
                position=self.position,
                last_command=self.applier.last_command,
                committed_at=self._now(),
            )
        self._written |= dict(rows)

    def _counts(self) -> LiveCounts:
        return LiveCounts(
            readings=self._readings,
            duplicates=self.gate.counts.duplicates,
            rejects=self._rejected,
            late=self._late,
            revisions=self.gate.counts.revisions,
            commands=self.queue.count("applied"),
            commands_refused=self.queue.count("refused"),
        )

    # --- derive and apply -----------------------------------------------------------------------

    def _derive_if_due(self) -> None:
        revised = self.gate.take_revisions()
        unknown = self.gate.take_unknown()
        if self.gate.watermark <= self.derived_to and not revised and not unknown:
            return
        until = max(self.gate.watermark, self.derived_to)
        silent = [sid for sid, (health, _, _) in self.gate.health().items() if health == "silent"]
        derived = self.deriver.derive(self.series, until=until, silent=silent, unknown=unknown)
        self.derived_to = until
        self._commit(derived_to=until)
        self.notices.send()
        committed = time.monotonic()
        self.summary.derives += 1
        for card in derived.cards:
            self._posted(card, committed)
        log(
            "live.derived",
            until=until.isoformat(),
            findings=derived.findings,
            cards=len(derived.cards),
            seconds=derived.seconds,
            revised=len(revised),
        )

    def _posted(self, card: NewCard, committed: float) -> None:
        arrived = None if card.first_seen is None else self._arrivals.get(card.first_seen)
        latency = None if arrived is None else round(committed - arrived, 3)
        posted = CardPosted(
            card.card, card.finding, None if card.first_seen is None else card.first_seen.isoformat(), latency
        )
        self.summary.cards.append(posted)
        log(
            "card.posted",
            card=card.card,
            finding=card.finding,
            first_seen=posted.first_seen,
            latency_s=latency,
        )

    def _apply(self) -> None:
        if self.applier.drain():
            self._commit()

    def _fill_summary(self) -> None:
        counts = self._counts()
        self.summary.readings = counts.readings
        self.summary.duplicates = counts.duplicates
        self.summary.rejects = counts.rejects
        self.summary.late = counts.late
        self.summary.revisions = counts.revisions
        self.summary.commands = counts.commands
        self.summary.commands_refused = counts.commands_refused
        self.summary.watermark = self.gate.watermark.isoformat()
        self.summary.derived_to = self.derived_to.isoformat()
        self.summary.notices = list(self.notices.posted)


def _long(readings: Sequence[Reading], tz: str) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "timestamp": pd.DatetimeIndex([r.at for r in readings], tz=tz).tz_convert(tz),
            "stream_id": [r.stream for r in readings],
            "value": [r.value for r in readings],
        }
    )


def _held_streams(series: Path) -> set[str]:
    catalogue = series / "streams.csv"
    if not catalogue.exists():
        return set()
    listed = pd.read_csv(catalogue)
    if "interval" not in listed.columns:
        return set()
    return set(listed.loc[listed["interval"] == CHANGE_OF_VALUE, "stream_id"].astype(str))


def _committed_end(series: Path, tz: str) -> dt.datetime:
    """The last reading of the store's committed series (the live segments left out)."""
    ends = [
        instant(pd.DatetimeIndex(pd.read_parquet(path, columns=["timestamp"])["timestamp"]).max())
        for path in sorted(series.glob("*.parquet"))
    ]
    if not ends:
        msg = f"no committed series under {series}"
        raise RuntimeError(msg)
    return max(ends).astimezone(ZoneInfo(tz))


def _command(delivery: Delivery) -> dict[str, object]:
    try:
        data = json.loads(delivery.payload)
    except ValueError:
        return {"id": f"unreadable-{delivery.token}", "raw": delivery.payload.decode(errors="replace")}
    return data if isinstance(data, dict) else {"id": f"unreadable-{delivery.token}", "raw": data}  # pyright: ignore[reportUnknownVariableType]


def open_run(space: Workspace, feed: Feed, *, options: LiveOptions | None = None) -> LiveRun:
    """A live run that holds the store; ``relate.OperationalError`` (storage locked) if another does."""
    try:
        return LiveRun(space, feed, options=options)
    except relate.OperationalError:
        feed.close()
        raise
