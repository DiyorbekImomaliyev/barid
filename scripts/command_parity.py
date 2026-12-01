"""Write the command parity fixture: what one fixed command sequence leaves in the campus graph.

Python applies the sequence to a copy of the campus store as the build applies a command: the
statement its kind names in ``queries/commands``, bound by the command's own keys (an absent key is
null), then its ledger event through ``ledger_append`` (the genesis first on a new chain). It records
each command's outcome, the events with their hashes, how many nodes and relationships the sequence
added, and the digests of four reads after it: the inbox (``agent_inbox``), the decisions, the notes
and the ledger.

The browser applies the same sequence to its own copy of the campus bundle and must reproduce all of
it (``web/src/lib/commands.test.ts``); ``tests/agent/test_command_parity.py`` checks this file
against a fresh run, so a change on either side fails a test until the file is written again.

Usage: uv run python scripts/command_parity.py [--check]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import relate

from barid.agent.digest import canonical, digest, rows_digest
from barid.catalog import Catalog
from barid.schema import SCHEMA_VERSION

REPO = Path(__file__).resolve().parents[1]
STORE = REPO / "stores" / "qa-doh-campus.rl"
SESSION = REPO / "tests" / "agent" / "fixtures" / "inbox_campus.json"
FIXTURE = REPO / "tests" / "agent" / "fixtures" / "command_parity.json"
GENESIS_PREV_HASH = "sha256:" + "0" * 64

INBOX_PARAMS: dict[str, Any] = {"building": None, "limit": 500}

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
       [(f)-[:SILENCES]->(r) | r.id] AS silences
ORDER BY id"""

LEDGER = """\
MATCH (e:LedgerEvent)
OPTIONAL MATCH (e)-[:PREV]->(p:LedgerEvent)
OPTIONAL MATCH (e)-[:RECORDS]->(s)
RETURN e.id AS id, e.seq AS seq, e.kind AS kind, e.subject AS subject, toString(e.at) AS at,
       e.payload_json AS payload_json, e.prev_hash AS prev_hash, e.hash AS hash,
       p.id AS prev, s.id AS records
ORDER BY seq"""

# The reads the copy makes to apply a command; web/src/lib/commands.ts runs the same text.
SITES = "MATCH (s:Site) RETURN s.id AS id ORDER BY id"
HEAD = (
    "MATCH (e:LedgerEvent) WHERE e.id = $stem + toString(e.seq) "
    "RETURN e.seq AS seq, e.hash AS hash ORDER BY e.seq DESC LIMIT 1"
)
DONE = {
    "decided": "OPTIONAL MATCH (d:Decision {id: $subject}) RETURN d IS NOT NULL AS done",
    "feedback_added": "OPTIONAL MATCH (f:Feedback {id: $subject}) RETURN f IS NOT NULL AS done",
    "feedback_retracted": (
        "OPTIONAL MATCH (f:Feedback {id: $subject}) RETURN coalesce(f.closed_by = $id, false) AS done"
    ),
}


def sequence() -> list[dict[str, Any]]:
    """The scripted session's commands, then one replayed and one the card's state refuses."""
    commands: list[dict[str, Any]] = json.loads(SESSION.read_text("utf-8"))["commands"]
    by_id = {c["id"]: c for c in commands}
    refused = {**by_id["cmd-0001"], "id": "cmd-0007", "target": by_id["cmd-0003"]["target"]}
    return [*commands, by_id["cmd-0001"], refused]


def recorded(command: dict[str, Any]) -> tuple[str, str]:
    """The ledger event kind for a command, and its subject."""
    if command["kind"] in {"approve", "dismiss", "withdraw"}:
        return "decided", "D-" + command["id"]
    if command["kind"] == "retract":
        return "feedback_retracted", command["target"]
    return "feedback_added", "F-" + command["id"]


def _rows(
    db: relate.Connection, statement: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(statement, params or {}).fetchall()]


def _append(db: relate.Connection, catalog: Catalog, body: dict[str, Any]) -> dict[str, Any]:
    event = {**body, "hash": digest(body)}
    if len(_rows(db, catalog.get("ledger_append").statement, event)) != 1:
        msg = f"the ledger refused {event['id']}"
        raise RuntimeError(msg)
    return event


def apply(
    db: relate.Connection, catalog: Catalog, command: dict[str, Any]
) -> tuple[str, list[dict[str, Any]]]:
    """Apply one command and append its event; the outcome and the events appended (the genesis first)."""
    query = next(q for q in catalog.of_kind("commands") if command["kind"] in q.meta.get("commands", []))
    kind, subject = recorded(command)
    done = _rows(db, DONE[kind], {"subject": subject, "id": command["id"]})[0]["done"]
    if not _rows(db, query.statement, {name: command.get(name) for name in query.params}):
        return "refused", []
    if done:
        return "replayed", []
    [site] = [r["id"] for r in _rows(db, SITES)]
    appended: list[dict[str, Any]] = []
    head = next(iter(_rows(db, HEAD, {"stem": f"E-{site}-"})), None)
    if head is None:
        genesis = {
            "id": f"E-{site}-0",
            "seq": 0,
            "kind": "genesis",
            "subject": site,
            "at": command["at"],
            "payload_json": canonical({"site": site, "schema_version": SCHEMA_VERSION}),
            "prev_hash": GENESIS_PREV_HASH,
        }
        head = _append(db, catalog, genesis)
        appended.append(head)
    seq = int(head["seq"]) + 1
    body = {
        "id": f"E-{site}-{seq}",
        "seq": seq,
        "kind": kind,
        "subject": subject,
        "at": command["at"],
        "payload_json": canonical(command),
        "prev_hash": head["hash"],
    }
    return "applied", [*appended, _append(db, catalog, body)]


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
            "each command's outcome, the ledger events with their hashes, what the sequence added, and the "
            "digests of four reads after it. Both sides must reproduce every value."
        ),
        "commands": commands,
        "outcomes": outcomes,
        "events": events,
        "added": {"nodes": after[0] - nodes, "relationships": after[1] - rels},
        "reads": reads,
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
