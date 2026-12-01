"""The tamper-evident ledger: a site's hash chain of ``LedgerEvent`` nodes, appended and verified.

Event ``seq`` of site ``S`` is ``E-S-<seq>``. Its hash is ``sha256:`` + the SHA-256 of the
canonical JSON of the event without its hash (:func:`barid.agent.digest.digest`: the rule
``queries/contract/ledger_event.schema.json`` states and ``tests/agent/fixtures/hash_parity.json``
fixes, so the browser computes the same hash), and its ``prev_hash`` is the hash of event
``seq - 1``, all zeros for the genesis. ``queries/commands/ledger_append`` writes an event only
at the head, so the chain cannot fork; :func:`verify` recomputes it from the genesis and names
the first event whose stored text no longer gives its hash.

An event is recorded once: appending an event whose kind and subject the chain already holds
returns the recorded one, so applying a command or building a store twice adds nothing.

What the chain proves is that no event changed after its head was published
(``Bundle.ledger_head``, and git for a committed store). Someone with write access could build
a whole new chain; publishing the head is what makes that visible.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass
from typing import Any

import relate

from barid.agent.digest import canonical, digest
from barid.catalog import Catalog
from barid.schema import SCHEMA_VERSION, Label

__all__ = [
    "EVENT_KINDS",
    "GENESIS_HASH",
    "LedgerError",
    "LedgerEvent",
    "Verdict",
    "append",
    "event_at",
    "events",
    "head",
    "site_of",
    "verify",
]

GENESIS_HASH = "sha256:" + "0" * 64
EVENT_KINDS = (
    "genesis",
    "judgment_written",
    "card_created",
    "decided",
    "feedback_added",
    "feedback_retracted",
    "outcome_recorded",
    "graded",
)
MAX_EVENTS = 100_000
"""More events than this in one store and verification stops: the chain is not what Barid writes."""

_ONCE = frozenset({"genesis", "judgment_written", "card_created", "outcome_recorded", "graded"})
"""Kinds a build records once per subject: a later refresh of the subject is not a new event."""

_EVENTS = f"""
MATCH (e:{Label.LEDGER_EVENT})
RETURN e.id AS id, e.seq AS seq, e.kind AS kind, e.subject AS subject, toString(e.at) AS at,
       e.payload_json AS payload_json, e.prev_hash AS prev_hash, e.hash AS hash
ORDER BY seq
LIMIT $limit
"""
_HEAD = f"""
MATCH (e:{Label.LEDGER_EVENT})
RETURN e.id AS id, e.seq AS seq, e.kind AS kind, e.subject AS subject, toString(e.at) AS at,
       e.payload_json AS payload_json, e.prev_hash AS prev_hash, e.hash AS hash
ORDER BY seq DESC
LIMIT 1
"""
_RECORDED = f"""
MATCH (e:{Label.LEDGER_EVENT} {{kind: $kind, subject: $subject}})
RETURN e.id AS id, e.seq AS seq, e.kind AS kind, e.subject AS subject, toString(e.at) AS at,
       e.payload_json AS payload_json, e.prev_hash AS prev_hash, e.hash AS hash
ORDER BY seq
LIMIT 1
"""
_SITES = f"MATCH (s:{Label.SITE}) RETURN s.id AS id ORDER BY id LIMIT 2"
_PUBLISHED = f"MATCH (b:{Label.BUNDLE}) RETURN b.ledger_head AS head ORDER BY b.id LIMIT 1"


class LedgerError(RuntimeError):
    """The chain refused an event, or the store has no single site to chain for."""


@dataclass(frozen=True, slots=True)
class LedgerEvent:
    """One link of the chain, as ``ledger_event.schema.json`` states it."""

    id: str
    seq: int
    kind: str
    subject: str
    at: str
    payload_json: str
    prev_hash: str
    hash: str

    def body(self) -> dict[str, Any]:
        """The event without its hash: what the hash is computed over."""
        return {k: v for k, v in asdict(self).items() if k != "hash"}

    @classmethod
    def make(
        cls,
        site: str,
        after: LedgerEvent | None,
        *,
        kind: str,
        subject: str,
        at: str | dt.datetime,
        payload: dict[str, Any],
    ) -> LedgerEvent:
        """The event that follows ``after`` (None: the genesis), with its hash computed."""
        seq = 0 if after is None else after.seq + 1
        prev = GENESIS_HASH if after is None else after.hash
        text, when = canonical(payload), event_at(at)
        body = {
            "id": f"E-{site}-{seq}",
            "seq": seq,
            "kind": kind,
            "subject": subject,
            "at": when,
            "payload_json": text,
            "prev_hash": prev,
        }
        return cls(f"E-{site}-{seq}", seq, kind, subject, when, text, prev, digest(body))


def event_at(value: str | dt.datetime) -> str:
    """An instant as an event states it: seconds, with its offset, ``Z`` for UTC.

    That is the text Relate's ``toString`` gives back for the stored date-time, so the hash a
    writer computed is the hash :func:`verify` recomputes. A zone name in brackets is dropped.
    """
    moment = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(value.split("[", 1)[0])
    if moment.tzinfo is None:
        msg = f"an event time needs an offset: {value!r}"
        raise ValueError(msg)
    text = moment.replace(microsecond=0).isoformat()
    return text.removesuffix("+00:00") + "Z" if moment.utcoffset() == dt.timedelta(0) else text


def site_of(db: relate.Connection) -> str:
    """The one site a store's chain is for."""
    rows = db.execute(_SITES).fetchall()
    if len(rows) != 1:
        msg = f"a ledger chain needs exactly one site in the store, found {len(rows)}"
        raise LedgerError(msg)
    return str(rows[0]["id"])


def events(db: relate.Connection) -> list[LedgerEvent]:
    """The chain in order, as stored."""
    return [_event(dict(r)) for r in db.execute(_EVENTS, {"limit": MAX_EVENTS + 1}).fetchall()]


def head(db: relate.Connection) -> LedgerEvent | None:
    rows = db.execute(_HEAD).fetchall()
    return _event(dict(rows[0])) if rows else None


def append(
    db: relate.Connection,
    catalog: Catalog,
    kind: str,
    subject: str,
    *,
    at: str | dt.datetime,
    payload: dict[str, Any],
) -> LedgerEvent:
    """Append one event at the head through ``ledger_append``; returns it.

    An empty chain starts with its genesis at the same time. An event the chain already holds
    for this kind and subject is returned as recorded; for a command's event the payload must
    then be the same command, or the append is refused.
    """
    if kind not in EVENT_KINDS or kind == "genesis":
        msg = f"unknown ledger event kind {kind!r}"
        raise LedgerError(msg)
    recorded = db.execute(_RECORDED, {"kind": kind, "subject": subject}).fetchall()
    if recorded:
        event = _event(dict(recorded[0]))
        if event.payload_json != canonical(payload) and kind not in _ONCE:
            msg = f"{event.id} already records {kind} {subject} with another payload"
            raise LedgerError(msg)
        return event
    last = head(db)
    if last is None:
        site = site_of(db)
        genesis = {"site": site, "schema_version": SCHEMA_VERSION}
        last = _write(
            db, catalog, LedgerEvent.make(site, None, kind="genesis", subject=site, at=at, payload=genesis)
        )
    site = last.id.removeprefix("E-").rsplit("-", 1)[0]
    return _write(
        db, catalog, LedgerEvent.make(site, last, kind=kind, subject=subject, at=at, payload=payload)
    )


def _write(db: relate.Connection, catalog: Catalog, event: LedgerEvent) -> LedgerEvent:
    if not db.execute(catalog.get("ledger_append").statement, asdict(event)).fetchall():
        msg = f"the chain refused {event.id} ({event.kind} {event.subject}): it is not next at the head"
        raise LedgerError(msg)
    return event


@dataclass(frozen=True, slots=True)
class Verdict:
    """What :func:`verify` found: the chain's length and head, or the first event that breaks it."""

    events: int
    head: LedgerEvent | None
    first_bad: str | None
    problem: str | None
    published: str | None
    """``Bundle.ledger_head``: the head the store was published with, or None."""

    @property
    def ok(self) -> bool:
        return self.problem is None


def verify(db: relate.Connection) -> Verdict:
    """Recompute the chain from its genesis and compare its head with the published one.

    Every event must sit at its position, carry the hash of the event before it, and hash to
    its stored ``hash``; the first that does not is named. A published head must be an event
    of the chain (commands applied to a copy after publishing move the head past it).
    """
    chain = events(db)
    published_rows = db.execute(_PUBLISHED).fetchall()
    published = (
        None if not published_rows or published_rows[0]["head"] is None else str(published_rows[0]["head"])
    )
    last = chain[-1] if chain else None
    if len(chain) > MAX_EVENTS:
        return Verdict(len(chain), last, chain[MAX_EVENTS].id, f"more than {MAX_EVENTS} events", published)
    prev = GENESIS_HASH
    site = chain[0].subject if chain else None
    for position, event in enumerate(chain):
        problem = _problem(event, position, prev, site)
        if problem is not None:
            return Verdict(len(chain), last, event.id, problem, published)
        prev = event.hash
    if published is not None and published not in {e.hash for e in chain}:
        where = last.id if last else "the empty chain"
        return Verdict(len(chain), last, where, f"no event has the published head {published}", published)
    return Verdict(len(chain), last, None, None, published)


def _problem(event: LedgerEvent, position: int, prev: str, site: str | None) -> str | None:
    """The first rule ``event`` breaks at ``position``, after an event whose hash is ``prev``."""
    checks = (
        (
            event.seq == position,
            f"it is number {event.seq} where {position} belongs: an event is missing or repeated",
        ),
        (
            (position == 0) == (event.kind == "genesis") and event.kind in EVENT_KINDS,
            f"kind {event.kind!r} cannot stand at position {position}",
        ),
        (event.id == f"E-{site}-{event.seq}", f"its id is not E-{site}-{event.seq}"),
        (event.prev_hash == prev, "its prev_hash is not the hash of the event before it"),
        (
            digest(event.body()) == event.hash,
            "its content does not give its hash: the event was changed after it was written",
        ),
        (_canonical_json(event.payload_json), "its payload is not canonical JSON"),
    )
    return next((problem for holds, problem in checks if not holds), None)


def _canonical_json(text: str) -> bool:
    try:
        return canonical(json.loads(text)) == text
    except json.JSONDecodeError:
        return False


def _event(row: dict[str, Any]) -> LedgerEvent:
    return LedgerEvent(
        id=str(row["id"]),
        seq=int(row["seq"]),
        kind=str(row["kind"]),
        subject=str(row["subject"]),
        at=str(row["at"]),
        payload_json=str(row["payload_json"]),
        prev_hash=str(row["prev_hash"]),
        hash=str(row["hash"]),
    )
