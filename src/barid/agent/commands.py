"""Commands: a person's actions on the inbox, and the only writer of a ``Decision``.

A command is one JSON object (``queries/contract/command.schema.json``): ``approve``,
``dismiss``, ``withdraw``, ``note``, ``expect``, ``confirm`` or ``retract``. :func:`apply` runs
its shared statement in ``queries/commands`` (the browser runs the same file), bound by the
command's own keys, and in the same transaction appends the hash-chained ledger event that
holds the command (:mod:`barid.agent.audit`). A statement returns one row when it applied and
none when the card's state does not allow it; a refused command writes nothing, ledger
included, and says why.

Before it is applied, a command reads three ways:

* :func:`preview`: what will change, in words, ending with the card's two effect lines;
* :func:`diff`: the graph change itself. The command runs in a transaction, the entities it
  touches are read back, and the transaction is rolled back;
* :func:`undo`: the command that undoes it. A withdrawal supersedes an approval and returns the
  card to new, to be decided again; a retraction closes a note; nothing is ever deleted. A
  dismissal, a withdrawal and a retraction have no undo of their own.

``dismiss`` needs a reason code from the pick-list. Dismissing as ``expected_use`` hands back a
prefilled ``expect`` command (:func:`expect_from`): the narrowest scope the card names, its rule
and a review date, so the next card is suppressed with a reason instead of repeated.

Applying the same command twice leaves the graph as applying it once: every write is keyed by
the command id and the ledger records the command once.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

import relate
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from barid.agent.audit import LedgerError, LedgerEvent, append, event_at, head
from barid.agent.digest import canonical
from barid.agent.inbox import effect_text, shown_work_order
from barid.catalog import Catalog, Query
from barid.schema import Label, Rel
from barid.store import transaction

__all__ = [
    "DECISION_KINDS",
    "FEEDBACK_KINDS",
    "REASON_CODES",
    "REVIEW_DAYS",
    "Applied",
    "Change",
    "Command",
    "CommandError",
    "CommandKind",
    "CommandRefusedError",
    "Preview",
    "apply",
    "approval_effect",
    "card_for",
    "diff",
    "expect_from",
    "parse",
    "preview",
    "recorded",
    "statement_for",
    "undo",
]

CommandKind = Literal["approve", "dismiss", "withdraw", "note", "expect", "confirm", "retract"]
ReasonCode = Literal["expected_use", "already_fixed", "wrong", "not_now"]
Scope = Literal["site", "building", "zone", "unit"]
REASON_CODES: tuple[str, ...] = get_args(ReasonCode)
DECISION_KINDS = ("approve", "dismiss", "withdraw")
FEEDBACK_KINDS = ("note", "expect", "confirm")
REVIEW_DAYS = 30
"""A prefilled note asks "still true?" this many days after it is written (docs/ai-ml-design.md, Memory)."""

_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$"
_ROLE = r"^[a-z]+(-[a-z]+)*$"
_INSTANT = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$"
_DAY = r"^\d{4}-\d{2}-\d{2}$"
_NOTE_KEYS = (frozenset({"reason", "scope"}), frozenset({"review_at", "valid_to", "rule_ids"}))
_KEYS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "approve": (frozenset(), frozenset({"reason", "work_order", "action"})),
    "dismiss": (frozenset({"reason_code"}), frozenset({"reason"})),
    "withdraw": (frozenset({"reason"}), frozenset()),
    "note": _NOTE_KEYS,
    "expect": _NOTE_KEYS,
    "confirm": _NOTE_KEYS,
    "retract": (frozenset({"reason"}), frozenset()),
}
"""Beyond id, kind, target, role and at: the keys each kind needs and the keys it may carry."""
_LEVELS: tuple[Scope, ...] = ("unit", "zone", "building", "site")
"""Note scopes, narrowest first."""
_OPTIONAL = ("reason", "reason_code", "scope", "review_at", "valid_to", "rule_ids", "work_order", "action")


class CommandError(ValueError):
    """The command does not meet the contract, or has no undo."""


class CommandRefusedError(CommandError):
    """The command is valid but the graph does not allow it now; nothing was written."""


class Command(BaseModel):
    """One command, as ``command.schema.json`` states it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_ID)
    kind: CommandKind
    target: str = Field(min_length=3, description="A card id (C-...), or a note id (F-...) for retract.")
    role: str = Field(pattern=_ROLE, description="A role, never a person's name.")
    at: str = Field(pattern=_INSTANT)
    reason: str | None = Field(default=None, min_length=1)
    reason_code: ReasonCode | None = None
    scope: Scope | None = None
    review_at: str | None = Field(default=None, pattern=_DAY)
    valid_to: str | None = Field(default=None, pattern=_INSTANT)
    rule_ids: list[str] | None = Field(default=None, min_length=1)
    work_order: str | None = Field(default=None, min_length=1)
    action: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _fits_its_kind(self) -> Command:
        needed, allowed = _KEYS[self.kind]
        present = {key for key in _OPTIONAL if getattr(self, key) is not None}
        if self.kind == "dismiss" and self.reason_code is None:
            msg = f"dismiss needs a reason_code from the pick-list: {', '.join(REASON_CODES)}"
            raise ValueError(msg)
        if missing := sorted(needed - present):
            msg = f"{self.kind} needs {', '.join(missing)}"
            raise ValueError(msg)
        if extra := sorted(present - needed - allowed):
            msg = f"{self.kind} does not take {', '.join(extra)}"
            raise ValueError(msg)
        if self.kind in FEEDBACK_KINDS and self.review_at is None and self.valid_to is None:
            msg = f"{self.kind} needs an end (valid_to) or a review date (review_at)"
            raise ValueError(msg)
        prefix = "F-" if self.kind == "retract" else "C-"
        if not self.target.startswith(prefix) or any(ch.isspace() for ch in self.target):
            msg = f"{self.kind} targets {'a note (F-...)' if prefix == 'F-' else 'a card (C-...)'}"
            raise ValueError(msg)
        return self

    def payload(self) -> dict[str, Any]:
        """The command as its JSON file holds it: absent keys left out."""
        return self.model_dump(exclude_none=True)

    @property
    def event(self) -> tuple[str, str]:
        """The ledger event kind that records this command, and the id of what it records."""
        if self.kind in DECISION_KINDS:
            return "decided", f"D-{self.id}"
        if self.kind == "retract":
            return "feedback_retracted", self.target
        return "feedback_added", f"F-{self.id}"


def parse(data: Mapping[str, Any]) -> Command:
    """A command from its JSON object; a command the contract refuses raises :class:`CommandError`."""
    try:
        return Command.model_validate(dict(data))
    except ValidationError as exc:
        reasons = "; ".join(
            (f"{e['loc'][0]}: " if e["loc"] else "") + str(e["msg"]).removeprefix("Value error, ")
            for e in exc.errors()
        )
        msg = f"command {data.get('id', '?')!r} refused: {reasons}"
        raise CommandError(msg) from exc


@dataclass(frozen=True, slots=True)
class Applied:
    """A command the graph took: the statement's row, the ledger event, and any prefilled follow-up."""

    command: Command
    row: dict[str, Any]
    event: LedgerEvent
    follow_up: Command | None = None


def statement_for(catalog: Catalog, kind: str) -> Query:
    """The shared statement that applies commands of ``kind``."""
    for query in catalog.of_kind("commands"):
        if kind in query.meta.get("commands", []):
            return query
    msg = f"no statement in queries/commands applies {kind!r}"
    raise CommandError(msg)


def apply(db: relate.Connection, catalog: Catalog, command: Command) -> Applied:
    """Apply ``command`` and append its ledger event, in one transaction."""
    with transaction(db):
        row, event = _apply(db, catalog, command)
    follow_up = None
    if command.kind == "dismiss" and command.reason_code == "expected_use":
        follow_up = expect_from(db, command)
    return Applied(command, row, event, follow_up)


def _apply(db: relate.Connection, catalog: Catalog, command: Command) -> tuple[dict[str, Any], LedgerEvent]:
    query = statement_for(catalog, command.kind)
    payload = command.payload()
    rows = [
        dict(r) for r in db.execute(query.statement, {n: payload.get(n) for n in query.params}).fetchall()
    ]
    if len(rows) != 1:
        raise CommandRefusedError(_why_refused(db, command))
    kind, subject = command.event
    try:
        return rows[0], append(db, catalog, kind, subject, at=command.at, payload=payload)
    except LedgerError as exc:
        msg = (
            f"{command.kind} refused: command id {command.id} was already applied with other content ({exc})"
        )
        raise CommandRefusedError(msg) from exc


# --- Reading the card --------------------------------------------------------------------------------

_CARD = f"""
MATCH (c:{Label.INBOX_ITEM} {{id: $card}})
OPTIONAL MATCH (c)-[:{Rel.RAISED_FOR}]->(:{Label.FINDING})-[:{Rel.DETECTED_BY}]->(r:{Label.RULE})
RETURN c.id AS id, c.state AS state, c.title AS title, c.site AS site, c.building AS building,
       c.zone AS zone, c.unit AS unit, c.work_order AS work_order, c.recommended_action AS action,
       c.effect_text AS effect_text, c.value_kwh AS kwh, c.metered AS metered, r.id AS rule,
       COLLECT {{ MATCH (w:{Label.INTERVENTION} {{id: c.work_order}}) RETURN w.status LIMIT 1 }}
         AS work_order_status,
       COLLECT {{ MATCH (a:{Label.DECISION} {{kind: 'approve'}})-[:{Rel.DECIDES}]->(c)
                  WHERE NOT EXISTS {{ MATCH (:{Label.DECISION})-[:{Rel.SUPERSEDES}]->(a) }}
                  RETURN a.id + ' ' + coalesce(a.work_order, '') LIMIT 1 }} AS approval
LIMIT 1
"""
_NOTE = f"""
MATCH (f:{Label.FEEDBACK} {{id: $note}})-[:{Rel.ABOUT}]->(x)
RETURN f.id AS id, f.kind AS kind, f.scope AS scope, x.id AS about, f.closed_by AS closed_by,
       COLLECT {{ MATCH (c:{Label.INBOX_ITEM} {{suppressed_by: f.id}}) RETURN c.id LIMIT 50 }} AS suppressed
LIMIT 1
"""
_EXISTS = f"MATCH (n:{Label.ADDRESSABLE} {{id: $id}}) RETURN n.primary_label AS label LIMIT 1"
_UNKNOWN_RULES = f"""
UNWIND $ids AS id
WITH DISTINCT id
WHERE NOT EXISTS {{ MATCH (:{Label.RULE} {{id: id}}) }}
RETURN id ORDER BY id LIMIT 100
"""
_WORK_ORDER = (
    f"MATCH (w:{Label.INTERVENTION} {{id: $id}}) RETURN w.status AS status, w.action AS action LIMIT 1"
)


def approval_effect(db: relate.Connection, command: Command) -> str:
    """The one sentence on what an approve command does, from the command and the work order it names.

    For the card's own work order it is the sentence the card carries.
    """
    card = _card(db, command.target)
    if command.kind != "approve" or card is None:
        msg = f"only an approve command on a card has effect lines, not {command.kind} {command.target}"
        raise CommandError(msg)
    work_order = command.work_order or str(card["work_order"])
    rows = db.execute(_WORK_ORDER, {"id": work_order}).fetchall()
    status = rows[0]["status"] if rows else None
    return effect_text(
        work_order,
        sized=bool(card["kwh"]),
        opens=status in (None, "proposed"),
        metered=card["metered"] is not False,
    )


_EXPLAINED = f"""
MATCH (c:{Label.INBOX_ITEM})-[:{Rel.EXPLAINED_BY}]->(:{Label.JUDGMENT} {{id: $judgment}})
RETURN c.id AS card ORDER BY c.rank LIMIT 2
"""


def card_for(db: relate.Connection, target: str) -> str:
    """A card id from a card id or from the judgment that explains one card, as the CLI accepts."""
    if not target.startswith("J-"):
        return target
    rows = [str(r["card"]) for r in db.execute(_EXPLAINED, {"judgment": target}).fetchall()]
    if len(rows) != 1:
        msg = f"judgment {target} explains {'no card' if not rows else 'more than one card'}; name the card"
        raise CommandError(msg)
    return rows[0]


def _card(db: relate.Connection, card: str) -> dict[str, Any] | None:
    rows = db.execute(_CARD, {"card": card}).fetchall()
    return dict(rows[0]) if rows else None


def _note(db: relate.Connection, note: str) -> dict[str, Any] | None:
    rows = db.execute(_NOTE, {"note": note}).fetchall()
    return dict(rows[0]) if rows else None


def _taken(db: relate.Connection, entity: str) -> bool:
    return bool(db.execute(_EXISTS, {"id": entity}).fetchall())


def _why_refused(db: relate.Connection, command: Command) -> str:
    """The reason a statement returned no row, in the words the person will read."""
    refused = f"{command.kind} refused:"
    if command.kind == "retract":
        note = _note(db, command.target)
        closed = "there is no note" if note is None else f"it was already closed by {note['closed_by']}:"
        return f"{refused} {closed} {command.target}"
    card = _card(db, command.target)
    kind, subject = command.event
    if card is None:
        return f"{refused} there is no card {command.target}"
    if kind == "decided" and _taken(db, subject):
        return f"{refused} command id {command.id} already decided something else"
    reasons = {
        "approve": f"{command.target} is {card['state']}; only a new or suppressed card can be decided",
        "dismiss": f"{command.target} is {card['state']}; only a new or suppressed card can be decided",
        "withdraw": f"{command.target} is {card['state']}; only an approved card can be withdrawn",
    }
    if command.kind in reasons:
        return f"{refused} {reasons[command.kind]}"
    return f"{refused} {_why_note_refused(db, command, card)}"


def _why_note_refused(db: relate.Connection, command: Command, card: dict[str, Any]) -> str:
    if card.get(command.scope or "") is None:
        return f"{command.target} names no {command.scope} for the note to be about"
    # A note that silenced no rule would silence every rule of its place, so an unknown id is refused.
    unknown = [str(r["id"]) for r in db.execute(_UNKNOWN_RULES, {"ids": command.rule_ids or []}).fetchall()]
    if unknown:
        return f"the graph has no rule {', '.join(unknown)} for the note to silence"
    return f"note id F-{command.id} is already about another entity"


# --- Expected use ------------------------------------------------------------------------------------


def expect_from(db: relate.Connection, dismissal: Command) -> Command:
    """The ``expect`` note a dismissal as expected use leads to, prefilled for the person to confirm.

    Its scope is the narrowest entity the card names (unit, zone, building, then site), it
    silences only the card's rule, and it asks "still true?" :data:`REVIEW_DAYS` days later.
    """
    card = _card(db, dismissal.target)
    if card is None:
        msg = f"there is no card {dismissal.target}"
        raise CommandError(msg)
    scope: Scope = next(level for level in _LEVELS if card[level] is not None)
    when = dt.datetime.fromisoformat(dismissal.at.replace("Z", "+00:00"))
    return Command(
        id=_derived(dismissal.id, "expect"),
        kind="expect",
        target=dismissal.target,
        role=dismissal.role,
        at=dismissal.at,
        reason=dismissal.reason or f"Expected use: {card['title']}.",
        scope=scope,
        review_at=(when.date() + dt.timedelta(days=REVIEW_DAYS)).isoformat(),
        rule_ids=None if card["rule"] is None else [str(card["rule"])],
    )


def _derived(command_id: str, suffix: str) -> str:
    """A new command id from another: ``<id>-<suffix>``, shortened by a hash when it would be too long."""
    derived = f"{command_id}-{suffix}"
    if len(derived) <= 64:
        return derived
    short = hashlib.sha256(command_id.encode()).hexdigest()[:12]
    return f"{command_id[: 64 - len(suffix) - 14]}-{short}-{suffix}"


# --- Undo --------------------------------------------------------------------------------------------


def undo(command: Command, *, role: str, at: str, reason: str) -> Command:
    """The command that undoes ``command``: a withdrawal of an approval, a retraction of a note."""
    common = {"id": _derived(command.id, "undo"), "role": role, "at": at, "reason": reason}
    if command.kind == "approve":
        return parse({**common, "kind": "withdraw", "target": command.target})
    if command.kind in FEEDBACK_KINDS:
        return parse({**common, "kind": "retract", "target": f"F-{command.id}"})
    msg = (
        f"a {command.kind} is final: "
        + {
            "dismiss": "the card stays dismissed; a recurring finding raises it again",
            "withdraw": "it is itself the undo of an approval",
            "retract": "it is itself the undo of a note; write a new note instead",
        }[command.kind]
    )
    raise CommandError(msg)


# --- Preview and diff --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Change:
    """One entity a command adds or changes, and the relationships it gains."""

    entity: str
    label: str
    added: bool
    properties: dict[str, tuple[Any, Any]] = field(default_factory=dict[str, tuple[Any, Any]])
    """Property name -> (before, after); before is None for an added entity."""
    links: list[str] = field(default_factory=list[str])
    """Relationships it gains, as ``TYPE target``."""

    def lines(self) -> list[str]:
        head_line = f"{'+' if self.added else '~'} {self.label} {self.entity}"
        props = [
            f"    {name}: {_shown(after)}"
            if self.added
            else f"    {name}: {_shown(before)} -> {_shown(after)}"
            for name, (before, after) in sorted(self.properties.items())
        ]
        return [
            head_line,
            *props,
            *(f"    -[:{link.split(' ', 1)[0]}]-> {link.split(' ', 1)[1]}" for link in self.links),
        ]


@dataclass(frozen=True, slots=True)
class Preview:
    """What a command would do: in words, as the graph change, and why it would be refused."""

    command: Command
    lines: list[str]
    changes: list[Change]
    refused: str | None = None

    def text(self) -> str:
        return "\n".join(self.lines)


_SNAPSHOT = f"""
UNWIND $ids AS id
MATCH (n:{Label.ADDRESSABLE} {{id: id}})
RETURN n.id AS id, n.primary_label AS label, properties(n) AS props,
       COLLECT {{ MATCH (n)-[r]->(m:{Label.ADDRESSABLE})
                  RETURN type(r) + ' ' + m.id AS link ORDER BY link LIMIT 50 }} AS links
LIMIT 50
"""


def diff(db: relate.Connection, catalog: Catalog, command: Command) -> list[Change]:
    """The graph change ``command`` makes, read back from a transaction that is then rolled back."""
    return preview(db, catalog, command).changes


def preview(db: relate.Connection, catalog: Catalog, command: Command) -> Preview:
    """What ``command`` would change, in words and as the graph change; the store is left as it was.

    The connection must be in autocommit mode (no transaction of the caller's is open), since
    the dry run ends in a rollback.
    """
    if not db.autocommit:
        msg = "preview needs a connection outside any transaction: its dry run is rolled back"
        raise CommandError(msg)
    card = None if command.kind == "retract" else _card(db, command.target)
    note = _note(db, command.target) if command.kind == "retract" else None
    ids = {command.target, f"D-{command.id}", f"F-{command.id}"}
    if card is not None:
        ids |= {str(card["work_order"]), *(str(a).split(" ", 1)[0] for a in card["approval"])}
        ids |= {command.work_order} if command.work_order else set()
    if note is not None:
        ids |= {str(c) for c in note["suppressed"]}
    db.autocommit = False
    try:
        before, last = _snapshot(db, ids), head(db)
        try:
            row, event = _apply(db, catalog, command)
        except CommandRefusedError as exc:
            return Preview(command, [str(exc)], [], refused=str(exc))
        stem = event.id.removesuffix(str(event.seq))
        appended = {f"{stem}{seq}" for seq in range(0 if last is None else last.seq + 1, event.seq + 1)}
        after = _snapshot(db, ids | appended | {str(v) for v in row.values() if isinstance(v, str)})
        # a note closes the same role's earlier note on its subject: read it through the new link
        superseded = (
            sorted(_linked(after[f"F-{command.id}"], Rel.SUPERSEDES))
            if command.kind in FEEDBACK_KINDS
            else []
        )
        after |= _snapshot(db, set(superseded))
    finally:
        db.rollback()
        db.autocommit = True
    before |= _snapshot(db, set(superseded) - set(before))
    changes = _changes(before, after)
    words = _words(db, command, card, note, row, superseded=superseded)
    words.append(f"The ledger appends {event.kind} {event.subject} as {event.id}.")
    if command.kind in FEEDBACK_KINDS:
        words.append(f"F-{command.id} comes FROM {event.id}; a note it closes is CLOSED_BY it.")
    elif command.kind == "retract":
        words.append(f"{command.target} is CLOSED_BY {event.id}.")
    return Preview(command, words, changes)


def _snapshot(db: relate.Connection, ids: set[str]) -> dict[str, dict[str, Any]]:
    rows = db.execute(_SNAPSHOT, {"ids": sorted(ids)}).fetchall()
    return {
        str(r["id"]): {"label": r["label"], "props": dict(r["props"]), "links": list(r["links"])}
        for r in rows
    }


def _linked(entity: dict[str, Any], rel: str) -> set[str]:
    """The ids an entity of a snapshot links to by ``rel``."""
    return {str(link).split(" ", 1)[1] for link in entity["links"] if str(link).startswith(f"{rel} ")}


def _changes(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[Change]:
    changes: list[Change] = []
    for entity in sorted(after):
        now, then = after[entity], before.get(entity)
        old: dict[str, Any] = {} if then is None else then["props"]
        props = {k: (old.get(k), v) for k, v in now["props"].items() if then is None or old.get(k) != v}
        props |= {k: (v, None) for k, v in old.items() if k not in now["props"]}
        links = [link for link in now["links"] if then is None or link not in then["links"]]
        if then is None or props or links:
            changes.append(Change(entity, str(now["label"]), then is None, props, links))
    return changes


def _words(
    db: relate.Connection,
    command: Command,
    card: dict[str, Any] | None,
    note: dict[str, Any] | None,
    row: dict[str, Any],
    *,
    superseded: list[str],
) -> list[str]:
    if command.kind == "retract":
        reopened = ", ".join(str(c) for c in row.get("reopened") or []) or "no card"
        return [
            f"Note {command.target} ({note['kind'] if note else 'note'}) closes at {command.at}, retracted: "
            f"{command.reason}. It stays in the graph for the audit view.",
            f"Cards it suppressed open again: {reopened}.",
        ]
    if card is None:
        return [f"{command.kind} applies to {command.target}."]
    title = f"{card['id']} ({card['title']})"
    if command.kind == "approve":
        lines = [
            f"{title} moves from {card['state']} to approved; work order "
            f"{shown_work_order(str(row['work_order']))} is authorised."
        ]
        return lines + approval_effect(db, command).splitlines()
    if command.kind == "dismiss":
        lines = [f"{title} moves from {card['state']} to dismissed: {command.reason_code}."]
        if command.reason_code == "expected_use":
            follow = expect_from(db, command)
            lines.append(
                f"Then an expect note about the {follow.scope} {card[str(follow.scope)]} is prefilled, "
                f"to review on {follow.review_at}; apply it to suppress the next card with a reason."
            )
        return lines
    if command.kind == "withdraw":
        return [
            f"{title} moves from approved to new and needs a decision again; approval {row['supersedes']} "
            "is superseded and kept.",
            "The work order stays: another card may share it, and nothing is deleted.",
        ]
    until = f"until {command.valid_to}" if command.valid_to else f"with a review on {command.review_at}"
    rules = f", for rules {', '.join(command.rule_ids)}" if command.rule_ids else ""
    lines = [
        f"A {command.kind} note F-{command.id} about the {command.scope} {row['about']} is in force from "
        f"{event_at(command.at)} {until}{rules}."
    ]
    if superseded:
        lines.append(
            f"It supersedes {', '.join(superseded)}, the same role's earlier note on the same subject, "
            "which closes and stays in the graph."
        )
    lines.append(
        "Whether it suppresses a card is decided by memory when the inbox is next built; "
        "a card on a safety-floor rule is ranked lower, never suppressed."
    )
    return lines


def _shown(value: Any) -> str:
    if isinstance(value, str):
        return value if len(value) <= 80 else value[:77] + "..."
    return "null" if value is None else str(value)


# --- Delivered again ---------------------------------------------------------------------------------

_RECORDED = f"""
MATCH (e:{Label.LEDGER_EVENT} {{kind: $kind, subject: $subject}})
RETURN e.payload_json AS payload
LIMIT 1
"""


def recorded(db: relate.Connection, command: Command) -> bool:
    """Whether the ledger already holds this very command, so a queue that delivers it again skips it.

    The same id with other content is not this command: applying it is refused by :func:`apply`.
    """
    kind, subject = command.event
    rows = db.execute(_RECORDED, {"kind": kind, "subject": subject}).fetchall()
    return bool(rows) and rows[0]["payload"] == canonical(command.payload())
