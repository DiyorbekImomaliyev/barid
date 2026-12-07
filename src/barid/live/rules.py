"""Rules on arrival: when windows close, run fault detection and post the cards, as a build does.

Nothing here judges or words anything. Each closed window runs the batch code over the series
cut at the watermark: :func:`barid.fdd.engine.evaluate_bindings` and
:func:`~barid.fdd.engine.fault_records` with the store's own fault-detection settings, the same
estimates, :func:`barid.fdd.writer.write_run`, then :func:`barid.agent.inbox.build_cards` and
:func:`barid.agent.build.record_chain` for the ledger, and the search entries of what changed
(:func:`barid.agent.search.write_entries`). A batch build over the same series therefore writes
the same findings and the same cards (tests hold them equal).

What is live is only how much is written. The rules are bound once; a fault case is written
again only when it changed (by its digest), with the rest of its rule and unit; the writer keeps
any finding a card, judgment or note points at (``keep_linked``). A stream silent for
``silent`` intervals gets a data gap from the batch gap detector, run on the live part of the
series, so a rule that cannot see its input says so instead of clearing.

The cards a derive posts for the first time go to ``on_posted`` (the live run's notices) once
their transaction has committed and before the ledger records them: a crash between the two
posts them again on the restart, and the hook finds what it already recorded.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import relate

from barid.agent.build import record_chain
from barid.agent.inbox import build_cards
from barid.agent.search import write_entries
from barid.catalog import Catalog
from barid.fdd.binding import bind, rule_queries
from barid.fdd.config import FddConfig, StreamThresholds, WeatherThresholds
from barid.fdd.engine import FaultRecord, RunResult, evaluate_bindings, fault_records
from barid.fdd.estimate import with_beyond_record_estimates, with_estimates, with_unscheduled_cooling
from barid.fdd.gaps import Gap, find_gaps, stream_refs
from barid.fdd.rules import rules_for
from barid.fdd.series import SeriesSource
from barid.fdd.writer import write_gaps, write_run
from barid.ingest.derive import stamp
from barid.live.series import LiveSeries
from barid.schema import Label, Rel, stamp_labels
from barid.stores.registry import STORES

__all__ = ["UNKNOWN_RULE", "CardsPosted", "Derived", "Deriver", "NewCard", "Profile"]

CardsPosted = Callable[[Sequence[str], dt.datetime], object]
"""Told the ids of the cards a derive posted for the first time, and the time it derived to."""

_RECORDED_CARDS = f"""
MATCH (e:{Label.LEDGER_EVENT} {{kind: 'card_created'}})
RETURN e.subject AS card
ORDER BY card
LIMIT 100000
"""
"""Cards the ledger records; a card posted by a derive that crashed before its ledger event is new."""
UNKNOWN_RULE = "stream_unknown"
_UNKNOWN = f"""
MERGE (r:{Label.RULE} {{id: $rule.id}})
SET r += $rule
WITH r
UNWIND $streams AS s
MERGE (f:{Label.FAULT} {{id: s.id}})
ON CREATE SET f.first_seen = datetime(s.first_seen), f.detected_at = datetime(s.first_seen)
SET f:{Label.FINDING},
    f += s.props,
    f.first_seen = CASE WHEN datetime(s.first_seen) < f.first_seen THEN datetime(s.first_seen)
                        ELSE f.first_seen END,
    f.last_seen = CASE WHEN f.last_seen IS NULL OR datetime(s.last_seen) > f.last_seen
                       THEN datetime(s.last_seen) ELSE f.last_seen END
MERGE (f)-[:{Rel.DETECTED_BY}]->(r)
"""
"""One open fault per stream that no Point or Meter carries, so the inbox has one card for it, not
one per reading. It sits on no equipment (there is none to name) and is never closed by the live
twin: a person adds the point to the graph, or dismisses the card."""
_UNKNOWN_RULE_PROPS = {
    "id": UNKNOWN_RULE,
    "title": "Readings from a stream the graph does not know",
    "phrase": "receives readings that no point or meter carries",
    "diagnosis": "The live feed delivers readings under a stream id that no Point or Meter carries.",
    "causes": [
        "a sensor added to the building system but not to the graph",
        "a point renamed in the building system",
        "a gateway publishing under the wrong stream id",
    ],
    "safety_floor": False,
}
_FIRST_SEEN = f"""
UNWIND $cards AS card
MATCH (c:{Label.INBOX_ITEM} {{id: card}})-[:{Rel.RAISED_FOR}]->(f:{Label.FINDING})
RETURN c.id AS card, f.id AS finding, toString(coalesce(f.first_seen, f.detected_at)) AS first_seen
LIMIT 100000
"""


@dataclass(frozen=True, slots=True)
class Profile:
    """How the store's own build runs fault detection and the inbox, read from its post-build hooks."""

    weather_aware: bool = False
    by_cause: bool = False

    @classmethod
    def of(cls, store_id: str) -> Profile:
        spec = STORES.get(store_id)
        hooks = spec.post_build if spec else ()
        return cls(
            weather_aware="barid.fdd.hooks:detect_hotel_faults" in hooks,
            by_cause="barid.agent.build:write_hotel_inbox_cards" in hooks,
        )


@dataclass(frozen=True, slots=True)
class NewCard:
    card: str
    finding: str
    first_seen: dt.datetime | None


@dataclass(frozen=True, slots=True)
class Derived:
    findings: int
    """Fault cases and data gaps written."""
    cards: tuple[NewCard, ...]
    """Cards this derive posted for the first time."""
    seconds: float


@dataclass(slots=True)
class _Case:
    digest: str
    pair: tuple[str, str]
    record: FaultRecord | None
    """The record as written (with its estimates), or None when the store already held it."""


def _digest(record: FaultRecord) -> str:
    text = repr((record.id, record.status, record.case, round(record.severity, 9), record.resolved_at))
    return hashlib.sha256(text.encode()).hexdigest()


def _gap_digest(gap: Gap) -> str:
    return f"{gap.id}|{gap.end.isoformat()}|{gap.open}"


class Deriver:
    """Fault detection and the inbox for one live store, kept in step with its watermark."""

    def __init__(
        self,
        db: relate.Connection,
        catalog: Catalog,
        *,
        profile: Profile,
        tz: str,
        silent_hours: float,
        live_from: dt.datetime,
        on_posted: CardsPosted | None = None,
    ) -> None:
        self._db, self._catalog, self._profile, self._tz = db, catalog, profile, tz
        self._on_posted = on_posted
        self._config = FddConfig(weather=WeatherThresholds(aware=profile.weather_aware))
        self._gap_config = FddConfig(stream=StreamThresholds(gap_hours=silent_hours))
        self._rules = rules_for()
        self._bindings = bind(db, self._rules, rule_queries())
        self._refs = stream_refs(db)
        self._live_from = live_from
        self._cases: dict[str, _Case] = {}
        self._gaps: dict[str, str] = {}
        self._cards = {str(r["card"]) for r in db.execute(_RECORDED_CARDS).fetchall()}
        self._carded_day: dt.date | None = live_from.date()
        """The day the cards were last refreshed on; a new day refreshes them (memory as of that day)."""

    def _evaluate(self, source: SeriesSource) -> tuple[RunResult, list[FaultRecord]]:
        result = evaluate_bindings(self._db, source, self._bindings, self._config, selected=self._rules)
        return result, fault_records(result, self._config)

    def seed(self, source: SeriesSource) -> int:
        """Take the cases the store already holds: the run over the series it was derived from."""
        _, records = self._evaluate(source)
        self._cases = {r.id: _Case(_digest(r), (r.rule.id, r.equipment_id), None) for r in records}
        return len(records)

    def derive(
        self,
        series: LiveSeries,
        *,
        until: dt.datetime,
        silent: Sequence[str] = (),
        unknown: Mapping[str, tuple[dt.datetime, dt.datetime]] | None = None,
    ) -> Derived:
        """Run the rules over every reading before ``until`` and post what changed.

        ``silent`` streams have their data gaps found; ``unknown`` streams (first and last reading)
        get their one open fault each.
        """
        started = time.perf_counter()
        source = series.source(until)
        written = self._write_faults(source)
        written += self._write_gaps(series, until, force=bool(silent))
        written += self._write_unknown(unknown or {})
        new_cards: tuple[NewCard, ...] = ()
        posted = bool(written) or self._carded_day != until.date()
        if posted:
            new_cards = self._post_cards(until)
        if written or new_cards:
            stamp_labels(self._db)
        if posted:
            write_entries(self._db)  # a card's words can change without a new card
        return Derived(written, new_cards, round(time.perf_counter() - started, 3))

    def _write_unknown(self, unknown: Mapping[str, tuple[dt.datetime, dt.datetime]]) -> int:
        """Write each unknown stream's fault; returns how many are new (an update posts no card)."""
        if not unknown:
            return 0
        ids = {stream: f"{UNKNOWN_RULE}:{stream}" for stream in unknown}
        known = {
            str(r["id"])
            for r in self._db.execute(
                f"MATCH (f:{Label.FAULT}) WHERE f.id IN $ids RETURN f.id AS id LIMIT 100000",
                {"ids": list(ids.values())},
            ).fetchall()
        }
        rows = [
            {
                "id": ids[stream],
                "first_seen": stamp(first, self._tz),
                "last_seen": stamp(last, self._tz),
                "props": {
                    "rule_id": UNKNOWN_RULE,
                    "title": _UNKNOWN_RULE_PROPS["title"],
                    "stream_id": stream,
                    "status": "open",
                    "severity": 0.0,
                    "severity_level": "low",
                    "note": _unknown_note(stream, first.astimezone(ZoneInfo(self._tz))),
                },
            }
            for stream, (first, last) in sorted(unknown.items())
        ]
        self._db.execute(_UNKNOWN, {"rule": _UNKNOWN_RULE_PROPS, "streams": rows}).consume()
        return sum(1 for stream in unknown if ids[stream] not in known)

    def _write_faults(self, source: SeriesSource) -> int:
        result, records = self._evaluate(source)
        current = {r.id: r for r in records}
        changed = [r for r in records if (c := self._cases.get(r.id)) is None or c.digest != _digest(r)]
        gone = [fid for fid in self._cases if fid not in current]
        pairs = {(r.rule.id, r.equipment_id) for r in changed} | {self._cases[f].pair for f in gone}
        if not pairs:
            return 0
        rewrite = [r for r in records if (r.rule.id, r.equipment_id) in pairs]
        fresh = [r for r in rewrite if self._needs_estimates(r)]
        estimated = with_estimates(fresh, source, self._tz)
        enriched = {r.id: r for r in with_beyond_record_estimates(self._db, estimated, source, self._tz)}
        enriched |= {
            r.id: r
            for r in with_unscheduled_cooling(
                self._db, list(enriched.values()), result, source, config=self._config, tz=self._tz
            )
        }
        rows = [enriched.get(r.id) or self._cached(r) for r in rewrite]
        evaluated = tuple(
            d for d in result.detections if (d.binding.rule.id, d.binding.equipment_id) in pairs
        )
        write_run(
            self._db,
            RunResult(evaluated, (), (), result.start, result.end),
            rows,
            self._config,
            keep_linked=True,
        )
        for fid in gone:
            del self._cases[fid]
        for row in rows:
            self._cases[row.id] = _Case(_digest(row), (row.rule.id, row.equipment_id), row)
        return len(changed) + len(gone)

    def _needs_estimates(self, record: FaultRecord) -> bool:
        case = self._cases.get(record.id)
        return case is None or case.record is None or case.digest != _digest(record)

    def _cached(self, record: FaultRecord) -> FaultRecord:
        case = self._cases[record.id]
        if case.record is None:
            msg = f"no written copy of {record.id}"
            raise LookupError(msg)
        return case.record

    def _write_gaps(self, series: LiveSeries, until: dt.datetime, *, force: bool) -> int:
        """Data gaps of streams silent since the live feed began (and the ones it closed since)."""
        if not force and not self._gaps:
            return 0
        source = series.source(until, since=self._live_from - dt.timedelta(days=1))
        gaps, _ = find_gaps(self._db, source, self._gap_config, refs=self._refs)
        live = [g for g in gaps if g.start >= self._live_from and (g.open or g.id in self._gaps)]
        changed = [g for g in live if self._gaps.get(g.id) != _gap_digest(g)]
        if changed:
            write_gaps(self._db, changed, (), self._gap_config)
            self._gaps |= {g.id: _gap_digest(g) for g in changed}
        return len(changed)

    def _post_cards(self, until: dt.datetime) -> tuple[NewCard, ...]:
        cards = build_cards(self._db, self._catalog, at=until, by_cause=self._profile.by_cause)
        self._carded_day = until.date()
        new = [c for c in cards if c not in self._cards]
        self._cards |= set(cards)
        if not new:
            return ()
        if self._on_posted is not None:
            self._on_posted(new, until)
        record_chain(self._db, self._catalog, approvals=None)
        rows = self._db.execute(_FIRST_SEEN, {"cards": new}).fetchall()
        return tuple(
            NewCard(str(r["card"]), str(r["finding"]), _instant(r["first_seen"]))
            for r in sorted(rows, key=_card_key)
        )


def _unknown_note(stream: str, first: dt.datetime) -> str:
    return (
        f"Readings for stream {stream} arrive from {first:%d %b %Y %H:%M} on, and no Point or Meter in "
        "the graph carries it. Each one is kept with this reason among the live twin's rejects and is "
        "not applied; once the graph carries the stream, they can be replayed."
    )


def _card_key(row: Any) -> str:
    return str(row["card"])


def _instant(text: object) -> dt.datetime | None:
    return None if text is None else dt.datetime.fromisoformat(str(text).split("[", 1)[0])
