"""Write the command parity fixture: what one fixed command sequence leaves in the campus graph.

Python applies the sequence to a copy of the campus store as ``barid inbox`` does
(``barid.agent.commands``): the statement its kind names in ``queries/commands``, then its ledger
event at the head of the chain the store was built with. It records that head, each command's
outcome, the events appended with their hashes, how many nodes and relationships the sequence added,
and the digests of four reads after it: the inbox (``agent_inbox``), the decisions, the notes and
the ledger.

The browser applies the same sequence to its own copy of the campus bundle and must reproduce all of
it (``web/src/lib/commands.test.ts``); ``tests/agent/test_command_parity.py`` checks this file
against a fresh run, so a change on either side fails a test until the file is written again.

Memory is checked beside it. The browser has no inbox build, so it runs memory's verdict after each
command that writes or closes a note (``web/src/lib/memory.ts``); Python's reference is
``barid.agent.memory.refresh`` run after the same commands. Each scenario applies a few note
commands to a fresh copy of the store and records, after every command, the cards memory touched:
their state, rank, flags and the notes behind them (``agent_inbox``), and every note's provenance
links (``LINKS``): the ledger event it comes FROM, the one it is CLOSED_BY and the notes it SUPERSEDES.

Usage: uv run python scripts/command_parity.py [--check]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import relate

from barid.agent import audit, commands, memory
from barid.agent.digest import rows_digest
from barid.catalog import Catalog
from barid.store import transaction

REPO = Path(__file__).resolve().parents[1]
STORE = REPO / "stores" / "qa-doh-campus.rl"
SESSION = REPO / "tests" / "agent" / "fixtures" / "inbox_campus.json"
FIXTURE = REPO / "tests" / "agent" / "fixtures" / "command_parity.json"

INBOX_PARAMS: dict[str, Any] = {"building": None, "limit": 500}
EVENT_FIELDS = ("id", "seq", "kind", "subject", "at", "payload_json", "prev_hash", "hash")

DECISIONS = """\
MATCH (d:Decision)
OPTIONAL MATCH (d)-[:DECIDES]->(c:InboxItem)
OPTIONAL MATCH (d)-[:SUPERSEDES]->(p:Decision)
OPTIONAL MATCH (d)-[:AUTHORISES]->(w:Intervention)
RETURN d.id AS id, d.kind AS kind, d.role AS role, toString(d.at) AS at, d.command_id AS command_id,
       c.id AS card, c.state AS card_state, d.reason AS reason, d.reason_code AS reason_code,
       d.work_order AS work_order, p.id AS supersedes, w.status AS work_order_status,
       toString(w.plan_frozen_at) AS plan_frozen_at
ORDER BY id"""

NOTES = """\
MATCH (f:Feedback)
OPTIONAL MATCH (f)-[:ABOUT]->(x)
RETURN f.id AS id, f.kind AS kind, f.text AS text, f.by_role AS by_role, f.scope AS scope,
       toString(f.valid_from) AS valid_from, toString(f.valid_to) AS valid_to,
       toString(f.review_at) AS review_at, toString(f.closed_at) AS closed_at,
       f.closed_reason AS closed_reason, f.closed_by AS closed_by, x.id AS about,
       [(f)-[:SILENCES]->(r) | r.id] AS silences,
       [(f)-[:FROM]->(e) | e.id] AS source, [(f)-[:CLOSED_BY]->(e) | e.id] AS closed_event
ORDER BY id"""

LINKS = """\
MATCH (f:Feedback)
RETURN f.id AS note, f.closed_reason AS closed_reason,
       COLLECT { MATCH (f)-[:FROM]->(e:LedgerEvent) RETURN e.id + ' ' + e.kind AS event ORDER BY event }
         AS source,
       COLLECT { MATCH (f)-[:CLOSED_BY]->(e:LedgerEvent) RETURN e.id + ' ' + e.kind AS event ORDER BY event }
         AS closed_by,
       COLLECT { MATCH (f)-[:SUPERSEDES]->(o:Feedback) RETURN o.id AS older ORDER BY older } AS supersedes
ORDER BY note"""
"""Each note's provenance: the event it comes FROM, the one it is CLOSED_BY, the notes it SUPERSEDES."""

LEDGER = """\
MATCH (e:LedgerEvent)
OPTIONAL MATCH (e)-[:PREV]->(p:LedgerEvent)
OPTIONAL MATCH (e)-[:RECORDS]->(s)
RETURN e.id AS id, e.seq AS seq, e.kind AS kind, e.subject AS subject, toString(e.at) AS at,
       e.payload_json AS payload_json, e.prev_hash AS prev_hash, e.hash AS hash,
       p.id AS prev, s.id AS records
ORDER BY seq"""


def sequence() -> list[dict[str, Any]]:
    """The scripted session's commands, then one replayed and one the card's state refuses; then the
    card whose approval was withdrawn approved again, and the withdrawal replayed (it changes nothing)."""
    commands: list[dict[str, Any]] = json.loads(SESSION.read_text("utf-8"))["commands"]
    by_id = {c["id"]: c for c in commands}
    refused = {**by_id["cmd-0001"], "id": "cmd-0007", "target": by_id["cmd-0003"]["target"]}
    again = {**by_id["cmd-0002"], "id": "cmd-0008", "at": "2026-12-03T09:30:00+03:00"}
    return [*commands, by_id["cmd-0001"], refused, again, by_id["cmd-0005"]]


ZONE = "ENG-L1-Z1"
RULE = "zone_overcooled_unscheduled"
FLOOR_RULE = "zone_too_cold"
FIRST = f"C-{RULE}:{ZONE}:20251221T0700"
SECOND = f"C-{RULE}:{ZONE}:20241216T0600"
SAFETY = f"C-{FLOOR_RULE}:ENG-L1-Z2:20260906T1600"
MIXED = f"C-{RULE}:LH-L1-Z1:20251217T0600"
"""A card of one cause whose lead finding is waste and which also holds a comfort breach (too cold)."""
NOTE_KINDS = ("note", "expect", "confirm", "retract")


def _note(
    id: str,
    kind: str,
    role: str,
    at: str,
    *,
    rule: str = RULE,
    review_at: str | None = "2027-01-04",
    **more: Any,
) -> dict[str, Any]:
    """A note command about the zone, silencing one rule."""
    command = {
        "id": id,
        "kind": kind,
        "target": FIRST if rule == RULE else SAFETY,
        "role": role,
        "at": at,
        "reason": f"{kind} by {role}",
        "scope": "zone",
        "review_at": review_at,
        "rule_ids": [rule],
        **more,
    }
    return {k: v for k, v in command.items() if v is not None}


def _retract(id: str, target: str, role: str, at: str) -> dict[str, Any]:
    return {"id": id, "kind": "retract", "target": target, "role": role, "at": at, "reason": "reopened"}


FM, CE = "facility-manager", "chief-engineer"
SCENARIOS: dict[str, list[dict[str, Any]]] = {
    "an expected note keeps the same zone's cards quiet": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00")
    ],
    "a same-role newer note supersedes the older": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00"),
        _note("mem-2", "expect", FM, "2026-12-03T09:05:00+03:00"),
    ],
    "another role's confirm leaves the card new with a conflict and both notes in force": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00"),
        _note("mem-2", "confirm", CE, "2026-12-03T09:05:00+03:00"),
    ],
    "the same role's confirm supersedes the note and the card reopens": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00"),
        _note("mem-2", "confirm", FM, "2026-12-03T09:05:00+03:00"),
    ],
    "keeping one of two notes: retract the other, the card is quiet again": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00"),
        _note("mem-2", "confirm", CE, "2026-12-03T09:05:00+03:00"),
        _retract("mem-3", "F-mem-2", CE, "2026-12-03T09:10:00+03:00"),
    ],
    "an expected note on a safety-floor rule lowers the rank and never suppresses": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00", rule=FLOOR_RULE),
    ],
    "a note on a card that also holds a comfort breach lowers the rank and never suppresses": [
        {**_note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00"), "target": MIXED, "scope": "unit"},
    ],
    "retract reopens, and saying the note again puts the card back as it was": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00"),
        _retract("mem-2", "F-mem-1", FM, "2026-12-03T09:05:00+03:00"),
        _note("mem-3", "expect", FM, "2026-12-03T09:10:00+03:00"),
    ],
    "a note whose review day has come returns the card with review_due": [
        _note("mem-1", "expect", FM, "2026-12-03T09:00:00+03:00", review_at="2026-12-05"),
        _note("mem-2", "note", CE, "2026-12-06T09:00:00+03:00", rule=FLOOR_RULE, review_at="2027-01-04"),
    ],
    "a note with an end date holds until it ends": [
        _note(
            "mem-1",
            "expect",
            FM,
            "2026-12-03T09:00:00+03:00",
            review_at=None,
            valid_to="2026-12-10T00:00:00+03:00",
        ),
        _note("mem-2", "note", CE, "2026-12-11T09:00:00+03:00", rule=FLOOR_RULE),
    ],
    "dismissing as expected use keeps the next card like it quiet": [
        {
            "id": "mem-1",
            "kind": "dismiss",
            "target": FIRST,
            "role": FM,
            "at": "2026-12-03T09:00:00+03:00",
            "reason_code": "expected_use",
        },
        _note("mem-2", "expect", FM, "2026-12-03T09:00:05+03:00"),
    ],
}


def _inbox_projection(db: relate.Connection, catalog: Catalog) -> list[dict[str, Any]]:
    """The cards memory touched, as ``agent_inbox`` shows them: state, rank, flags and notes."""
    rows = _rows(db, catalog.get("agent_inbox").statement, INBOX_PARAMS)
    return [
        {
            "id": r["id"],
            "state": r["state"],
            "rank": r["rank"],
            "flags": r["flags"],
            "notes": [n["id"] for n in r["notes"]],
        }
        for r in rows
        if r["state"] != "new" or r["notes"] or any(r["flags"].values())
    ]


def scenario(store: Path, catalog: Catalog, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply the commands to a fresh copy of ``store``, running memory after each note command."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / store.name
        shutil.copyfile(store, target)
        db = relate.connect(str(target))
        try:
            result: list[dict[str, Any]] = []
            for command in steps:
                outcome, _ = apply(db, catalog, command)
                if outcome == "applied" and command["kind"] in NOTE_KINDS:
                    with transaction(db):
                        memory.refresh(db, catalog, at=dt.datetime.fromisoformat(command["at"]))
                result.append(
                    {
                        "command": command["id"],
                        "outcome": outcome,
                        "cards": _inbox_projection(db, catalog),
                        "links": _rows(db, LINKS),
                    }
                )
            return result
        finally:
            db.close()


def _rows(
    db: relate.Connection, statement: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(statement, params or {}).fetchall()]


def apply(
    db: relate.Connection, catalog: Catalog, command: dict[str, Any]
) -> tuple[str, list[dict[str, Any]]]:
    """Apply one command; its outcome and the events it appended (none for a replay or a refusal)."""
    before = len(audit.events(db))
    try:
        commands.apply(db, catalog, commands.parse(command))
    except commands.CommandRefusedError:
        return "refused", []
    appended = [_event(e) for e in audit.events(db)[before:]]
    return ("applied" if appended else "replayed"), appended


def _event(event: audit.LedgerEvent) -> dict[str, Any]:
    return {name: getattr(event, name) for name in EVENT_FIELDS}


def _digest(db: relate.Connection, statement: str, params: dict[str, Any]) -> str:
    cursor = db.execute(statement, params)
    columns = [str(c) for c in cursor.columns]
    return rows_digest(columns, [dict(r) for r in cursor.fetchall()])


def _counts(db: relate.Connection) -> tuple[int, int]:
    row = _rows(db, "MATCH (n) WITH count(n) AS n OPTIONAL MATCH ()-[r]->() RETURN n, count(r) AS r")[0]
    return int(row["n"]), int(row["r"])


def expectation(store: Path = STORE) -> dict[str, Any]:
    """Apply the sequence to a copy of ``store`` and describe what it left."""
    catalog = Catalog.load(REPO / "queries")
    commands = sequence()
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / store.name
        shutil.copyfile(store, target)
        db = relate.connect(str(target))
        try:
            nodes, rels = _counts(db)
            built = audit.head(db)
            outcomes: list[str] = []
            events: list[dict[str, Any]] = []
            for command in commands:
                outcome, appended = apply(db, catalog, command)
                outcomes.append(outcome)
                events += appended
            after = _counts(db)
            reads = {
                "inbox": {
                    "query": "agent_inbox",
                    "params": INBOX_PARAMS,
                    "digest": _digest(db, catalog.get("agent_inbox").statement, INBOX_PARAMS),
                },
                **{
                    name: {"statement": statement, "digest": _digest(db, statement, {})}
                    for name, statement in (("decisions", DECISIONS), ("notes", NOTES), ("ledger", LEDGER))
                },
            }
        finally:
            db.close()
    return {
        "about": (
            "A fixed command sequence applied to the campus graph by Python (scripts/command_parity.py, "
            "on a copy of the store) and by the browser (web/src/lib/commands.ts, on a copy of the bundle): "
            "the head of the ledger the store was built with, each command's outcome, the events appended "
            "with their hashes, what the sequence added, and the digests of four reads after it. Both sides "
            "must reproduce every value."
        ),
        "commands": commands,
        "head": None if built is None else {"seq": built.seq, "hash": built.hash},
        "outcomes": outcomes,
        "events": events,
        "added": {"nodes": after[0] - nodes, "relationships": after[1] - rels},
        "reads": reads,
        "links": LINKS,
        "memory": [
            {"name": name, "commands": steps, "steps": scenario(store, catalog, steps)}
            for name, steps in SCENARIOS.items()
        ],
    }


def _text(value: dict[str, Any]) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the command parity fixture.")
    parser.add_argument("--check", action="store_true", help="fail if the committed fixture is out of date")
    args = parser.parse_args()
    text = _text(expectation())
    if args.check:
        if FIXTURE.read_text("utf-8") != text:
            print(
                f"{FIXTURE.relative_to(REPO)} is out of date: run scripts/command_parity.py", file=sys.stderr
            )
            return 1
        return 0
    FIXTURE.write_text(text, "utf-8")
    print(f"wrote {FIXTURE.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
