"""Memory: what people tell Barid about the building changes what it shows, and is never erased.

A note (``Feedback``) is written by a command (:mod:`barid.agent.commands`): ``expect`` (the
use was expected), ``confirm`` (this is a real fault) or ``note``. Every note is bi-temporal:

* valid time, ``valid_from`` to ``valid_to``: when it holds in the building. A note with no
  ``valid_to`` carries ``review_at``, the day its card comes back with "still true?";
* record time, ``recorded_at`` to ``closed_at``: when Barid believed it. A note is closed, never
  deleted: by the same role's newer note on the same subject (``superseded``, linked by
  ``SUPERSEDES``) or by a ``retract`` (``retracted``).

It names the role that said it (``by_role``) and its scope, the level of what it is about (unit,
zone, building or site; a prefilled note takes the narrowest the card names). Everything else a
note knows is a relationship, as in an agent-memory graph whose facts point at their evidence:

* ``(note)-[:ABOUT]->(place)`` and ``(note)-[:SILENCES]->(rule)`` (no rule: every rule there);
* ``(note)-[:FROM]->(event)``: the hash-chained ledger event of the command that wrote it, the
  episode its ``recorded_at`` comes from;
* ``(newer)-[:SUPERSEDES]->(note)`` and ``(note)-[:CLOSED_BY]->(event)``: what replaced or
  retracted it, and the event that recorded that.

``queries/checks/feedback_provenance`` holds every note to one ``FROM`` and every closed note to
one ``CLOSED_BY`` that agrees with its closing fields.

``queries/catalog/agent_feedback_in_force`` reads the notes in force on a card at a valid time
as known at a record time, and :func:`assess` decides the card from them:

1. a note whose review day has come brings the card back to the inbox (``review_due``);
2. a ``confirm`` keeps the card open, and with another role's suppressing note in force the card
   shows the disagreement (``conflict``) and both notes, for a person to settle;
3. a suppressing note (``expected`` or ``false_alarm``) on a safety-floor rule lowers the card's
   rank (``rank_lowered_by``) and never hides it;
4. otherwise the newest suppressing note suppresses the card (``suppressed_by``).

:func:`refresh` records that verdict on every open card through ``queries/commands/card_memory``;
the inbox build runs it, so a note changes what Barid shows the next time it builds the inbox.
:func:`recall` gives one card's verdict at any time, as known then or now, without writing, and
``queries/catalog/agent_memory_trail`` draws why a card is quiet: each note behind its verdict,
the event it comes from and the notes it superseded.

The read takes its times as date-times; ``agent_feedback_in_force`` binds each one once, at its
top, which takes a date-time from Python and text from the browser (whose WASM build takes JSON
parameters only) alike. Commands, ``card_memory`` among them, take theirs as text in both.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import relate

from barid.catalog import Catalog
from barid.schema import Label, Rel
from barid.store import run

__all__ = [
    "SUPPRESSING_KINDS",
    "AgentMemoryError",
    "Memory",
    "Note",
    "assess",
    "in_force",
    "recall",
    "refresh",
]

SUPPRESSING_KINDS = ("expected", "false_alarm")
"""Kinds of note that say a card needs no action."""
MAX_ROWS = 10_000
"""More card-note pairs in force than this at once means notes are misscoped; memory stops."""

_OPEN_CARDS = f"""
MATCH (c:{Label.INBOX_ITEM})
WHERE c.state IN ['new', 'suppressed']
RETURN c.id AS card,
       EXISTS {{
         MATCH (c)-[:{Rel.RAISED_FOR}|{Rel.COVERS}]->(:{Label.FINDING})-[:{Rel.DETECTED_BY}]->(s:{Label.RULE})
         WHERE s.safety_floor = true
       }} AS safety_floor,
       c.suppressed_by AS suppressed_by, c.rank_lowered_by AS rank_lowered_by,
       coalesce(c.conflict, false) AS conflict, coalesce(c.review_due, false) AS review_due,
       coalesce(c.note_ids, []) AS note_ids
ORDER BY card
LIMIT $limit
"""
"""The cards memory may change, with the verdict they carry now. A card is under a safety floor
when any finding it holds is: a card of one cause can hold a waste symptom and a comfort breach."""


class AgentMemoryError(RuntimeError):
    """Memory could not read every note in force, or the graph refused its verdict."""


@dataclass(frozen=True, slots=True)
class Note:
    """One note in force on one card, as ``agent_feedback_in_force`` returns it."""

    card: str
    safety_floor: bool
    id: str
    kind: str
    text: str
    by_role: str
    scope: str
    about: str
    silences: tuple[str, ...]
    """The rules it silences; empty means every rule of what it is about."""
    valid_from: str
    valid_to: str | None
    recorded_at: str
    review_at: str | None
    review_due: bool
    supersedes: str | None
    source: str | None
    """The ledger event it comes from: the command that wrote it."""

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Note:
        return cls(
            card=str(row["card"]),
            safety_floor=bool(row["safety_floor"]),
            id=str(row["feedback"]),
            kind=str(row["kind"]),
            text=str(row["text"]),
            by_role=str(row["by_role"]),
            scope=str(row["scope"]),
            about=str(row["about"]),
            silences=tuple(str(r) for r in row["silences"]),
            valid_from=str(row["valid_from"]),
            valid_to=_text(row["valid_to"]),
            recorded_at=str(row["recorded_at"]),
            review_at=_text(row["review_at"]),
            review_due=bool(row["review_due"]),
            supersedes=_text(row["supersedes"]),
            source=_text(row["source"]),
        )

    @property
    def suppresses(self) -> bool:
        return self.kind in SUPPRESSING_KINDS

    def order(self) -> tuple[dt.datetime, str]:
        """Oldest first: when it was recorded, then its id."""
        return _parsed(self.recorded_at), self.id


@dataclass(frozen=True, slots=True)
class Memory:
    """Memory's verdict on one card: the flags it carries and the notes behind them."""

    suppressed_by: str | None = None
    rank_lowered_by: str | None = None
    conflict: bool = False
    review_due: bool = False
    note_ids: tuple[str, ...] = ()

    @property
    def suppressed(self) -> bool:
        return self.suppressed_by is not None

    def params(self, card: str, at: dt.datetime) -> dict[str, Any]:
        """The parameters of ``card_memory``: a command, so its time goes as text, as in the browser."""
        return {
            "card": card,
            "at": _instant(at).isoformat(),
            "suppressed_by": self.suppressed_by,
            "rank_lowered_by": self.rank_lowered_by,
            "conflict": self.conflict,
            "review_due": self.review_due,
            "note_ids": list(self.note_ids) or None,
        }


def assess(notes: Iterable[Note], *, safety_floor: bool) -> Memory:
    """Decide a card from the notes in force on it (see the module docstring for the order)."""
    ordered = sorted(notes, key=Note.order)
    due = any(n.review_due for n in ordered)
    current = [n for n in ordered if not n.review_due]
    hiding = [n for n in current if n.suppresses]
    confirms = [n for n in current if n.kind == "confirm"]
    holds = bool(hiding) and not confirms and not due
    newest = hiding[-1].id if holds else None
    return Memory(
        suppressed_by=None if safety_floor else newest,
        rank_lowered_by=newest if safety_floor else None,
        conflict=any(c.by_role != h.by_role for c in confirms for h in hiding),
        review_due=due,
        note_ids=tuple(dict.fromkeys(n.id for n in ordered)),
    )


def in_force(
    db: relate.Connection,
    catalog: Catalog,
    subject: str | None,
    *,
    at: dt.datetime,
    known_at: dt.datetime | None = None,
) -> list[Note]:
    """The notes in force on card ``subject`` (None: on every card) at ``at``, as known at ``known_at``.

    ``known_at`` defaults to ``at``, the view as of that time; a later one is what Barid knows now
    about that time.
    """
    params = {
        "subject": subject,
        "at": _instant(at),
        "known_at": None if known_at is None else _instant(known_at),
        "limit": MAX_ROWS + 1,
    }
    rows = run(db, catalog.get("agent_feedback_in_force"), params)
    if len(rows) > MAX_ROWS:
        msg = f"more than {MAX_ROWS} notes in force on cards; check the notes' scopes before reading memory"
        raise AgentMemoryError(msg)
    return [Note.from_row(dict(row)) for row in rows]


def recall(
    db: relate.Connection,
    catalog: Catalog,
    card: str,
    *,
    at: dt.datetime,
    known_at: dt.datetime | None = None,
) -> Memory:
    """Memory's verdict on ``card`` at ``at`` as known at ``known_at``: the audit view, read only."""
    notes = in_force(db, catalog, card, at=at, known_at=known_at)
    return assess(notes, safety_floor=any(n.safety_floor for n in notes))


def refresh(db: relate.Connection, catalog: Catalog, *, at: dt.datetime) -> list[str]:
    """Record memory's verdict at ``at`` on every open card; returns the cards it changed.

    It writes through ``card_memory`` only where the verdict differs from the one the card
    carries, and opens no transaction of its own: the inbox build runs it inside its own.
    """
    cards = [dict(r) for r in db.execute(_OPEN_CARDS, {"limit": MAX_ROWS + 1}).fetchall()]
    if len(cards) > MAX_ROWS:
        msg = f"more than {MAX_ROWS} open cards; check the detectors before reading memory"
        raise AgentMemoryError(msg)
    notes: dict[str, list[Note]] = defaultdict(list)
    for note in in_force(db, catalog, None, at=at):
        notes[note.card].append(note)
    statement = catalog.get("card_memory").statement
    changed: list[str] = []
    for card in cards:
        verdict = assess(notes.get(card["card"], ()), safety_floor=bool(card["safety_floor"]))
        if verdict == _carried(card):
            continue
        rows = db.execute(statement, verdict.params(card["card"], at)).fetchall()
        if len(rows) != 1:
            msg = f"card {card['card']} refused memory's verdict {verdict}"
            raise AgentMemoryError(msg)
        changed.append(str(card["card"]))
    return changed


def _carried(card: Mapping[str, Any]) -> Memory:
    """The verdict a card carries now, from its stored flags."""
    return Memory(
        suppressed_by=_text(card["suppressed_by"]),
        rank_lowered_by=_text(card["rank_lowered_by"]),
        conflict=bool(card["conflict"]),
        review_due=bool(card["review_due"]),
        note_ids=tuple(str(n) for n in card["note_ids"]),
    )


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _instant(at: dt.datetime) -> dt.datetime:
    """An aware instant as the statements take it: a date-time to the second, with its offset."""
    if at.tzinfo is None or at.utcoffset() is None:
        msg = f"memory needs an instant with an offset, not {at.isoformat()}"
        raise ValueError(msg)
    return at.replace(microsecond=0)


def _parsed(text: str) -> dt.datetime:
    """A Relate zoned date-time as text (``...+03:00[Asia/Qatar]``) as an aware datetime."""
    return dt.datetime.fromisoformat(text.split("[", 1)[0])
