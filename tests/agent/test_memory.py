"""Memory: notes change what the inbox shows, keep their history and never hide a safety problem.

Each test is one acceptance line of the memory package, run on a copy of the campus store whose
cards are built at :data:`T0`. Notes go in through commands, as a person writes them, and the
inbox shows their effect after the next build, which records memory's verdict. A note's
provenance is a relationship: it comes FROM the ledger event of its command, and a closed note
is CLOSED_BY the event that closed it.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
from jsonschema import Draft202012Validator

from barid.agent.audit import verify
from barid.agent.commands import (
    Command,
    CommandError,
    CommandRefusedError,
    apply,
    expect_from,
    parse,
    preview,
)
from barid.agent.inbox import InboxCard, build_cards, read_cards
from barid.agent.memory import in_force, recall
from barid.catalog import Catalog
from barid.store import run

REPO = Path(__file__).resolve().parents[2]
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"
CARD_SCHEMA = Draft202012Validator(
    json.loads((REPO / "queries" / "contract" / "inbox_card.schema.json").read_text(encoding="utf-8"))
)
MEMORY_CHECKS = (
    "check_feedback_scope",
    "check_feedback_review_at",
    "check_feedback_validity",
    "check_feedback_provenance",
    "check_supersedes_same_role",
    "check_safety_floor_never_suppressed",
)
PROVENANCE = """
MATCH (f:Feedback {id: $id})
RETURN COLLECT { MATCH (f)-[:FROM]->(e:LedgerEvent) RETURN e.id + ' ' + e.kind AS e ORDER BY e } AS source,
       COLLECT { MATCH (f)-[:CLOSED_BY]->(e:LedgerEvent) RETURN e.id + ' ' + e.kind AS e ORDER BY e }
         AS closed_by
"""
T0 = "2026-12-03T09:00:00+03:00"
FM, ENGINEER = "facility-manager", "engineer"


def _t(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text)


@pytest.fixture
def campus(tmp_path: Path, catalog: Catalog) -> Iterator[relate.Connection]:
    if not CAMPUS.exists():
        pytest.skip("campus store not built")
    copy = tmp_path / "campus.rl"
    shutil.copyfile(CAMPUS, copy)
    db = relate.connect(str(copy))
    # These tests write notes of their own; the people's notes the store ships are set aside.
    db.execute("MATCH (n) WHERE n:Feedback OR n:Decision DETACH DELETE n").consume()
    build_cards(db, catalog, at=_t(T0))
    yield db
    db.close()


def _card(db: relate.Connection, catalog: Catalog, card: str) -> InboxCard:
    return next(c for c in read_cards(db, catalog) if c["id"] == card)


def _zone_card(db: relate.Connection, catalog: Catalog, rule: str) -> InboxCard:
    return next(c for c in read_cards(db, catalog) if c["finding"]["rule"] == rule and c["where"]["zone"])


def _note(kind: str, card: InboxCard, n: int, *, role: str = FM, at: str = T0, **keys: Any) -> Command:
    return parse(
        {
            "id": f"cmd-{kind}-{n}",
            "kind": kind,
            "target": card["id"],
            "role": role,
            "at": at,
            "reason": f"{kind} note {n}.",
            "scope": "zone",
            "rule_ids": [card["finding"]["rule"]],
        }
        | ({"review_at": "2027-03-01"} if "valid_to" not in keys else {})
        | keys
    )


def _violations(db: relate.Connection, catalog: Catalog) -> dict[str, int]:
    found = {check: len(db.execute(catalog.get(check).statement).fetchall()) for check in MEMORY_CHECKS}
    return {check: n for check, n in found.items() if n}


def _provenance(db: relate.Connection, note: str) -> tuple[list[str], list[str]]:
    """The events a note comes FROM and is CLOSED_BY, as ``<id> <kind>``."""
    row = db.execute(PROVENANCE, {"id": note}).fetchall()[0]
    return list(row["source"]), list(row["closed_by"])


# --- 1. A note is bi-temporal, scoped, signed by a role, and comes back for review -----------------


def test_a_note_is_bitemporal_narrowly_scoped_signed_and_needs_an_end_or_a_review(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    dismissal = parse(
        {"id": "cmd-dismiss-1", "kind": "dismiss", "target": card["id"], "role": FM, "at": T0}
        | {"reason_code": "expected_use", "reason": "The hall is booked on Fridays."}
    )
    note = expect_from(campus, dismissal)
    assert (note.scope, note.rule_ids, note.review_at) == ("zone", [card["finding"]["rule"]], "2027-01-02")
    event = apply(campus, catalog, note).event

    [row] = in_force(campus, catalog, card["id"], at=_t("2026-12-10T09:00:00+03:00"))
    assert (row.id, row.kind, row.by_role, row.scope, row.about, row.silences) == (
        f"F-{note.id}",
        "expected",
        FM,
        "zone",
        card["where"]["zone"],
        (card["finding"]["rule"],),
    )
    assert (row.valid_from, row.recorded_at, row.valid_to, row.review_at) == (T0, T0, None, "2027-01-02")
    assert row.source == event.id, "the note comes FROM the ledger event that records its command"
    assert _provenance(campus, row.id) == ([f"{event.id} feedback_added"], [])
    assert json.loads(event.payload_json)["id"] == note.id

    with pytest.raises(CommandError, match="needs an end"):
        parse(note.payload() | {"id": "cmd-open-ended", "review_at": None})
    bare = catalog.get("command_feedback")
    open_ended = note.payload() | {"id": "cmd-open-ended", "review_at": None}
    assert not campus.execute(bare.statement, {n: open_ended.get(n) for n in bare.params}).fetchall()
    assert not _violations(campus, catalog)


# --- 2. Same-role supersession -----------------------------------------------------------------------


def test_a_newer_note_from_the_same_role_supersedes_the_older_and_both_stay(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    first = _note("expect", card, 1)
    apply(campus, catalog, first)
    other_role = _note("expect", card, 2, role=ENGINEER, at="2026-12-04T09:00:00+03:00")
    apply(campus, catalog, other_role)
    newer = _note("expect", card, 3, at="2026-12-05T09:00:00+03:00", review_at="2027-04-01")

    shown = preview(campus, catalog, newer)
    assert f"It supersedes F-{first.id}" in shown.text()
    [closed] = [c for c in shown.changes if c.entity == f"F-{first.id}"]
    assert not closed.added and closed.properties["closed_reason"] == (None, "superseded")
    assert f"SUPERSEDES F-{first.id}" in next(c for c in shown.changes if c.entity == f"F-{newer.id}").links
    event = apply(campus, catalog, newer).event
    assert apply(campus, catalog, newer).event == event  # a replay changes nothing
    assert _provenance(campus, f"F-{first.id}")[1] == [f"{event.id} feedback_added"], (
        "the older note is CLOSED_BY the event of the note that superseded it"
    )
    assert _provenance(campus, f"F-{newer.id}") == ([f"{event.id} feedback_added"], [])

    kept = campus.execute(
        "MATCH (f:Feedback) WHERE f.id IN $ids "
        "RETURN f.id AS id, f.closed_reason AS reason, toString(f.closed_at) AS closed, "
        "COUNT { (f)-[:SUPERSEDES]->() } AS supersedes ORDER BY id",
        {"ids": [f"F-{c.id}" for c in (first, other_role, newer)]},
    ).fetchall()
    assert [tuple(dict(r).values()) for r in kept] == [
        (f"F-{first.id}", "superseded", "2026-12-05T09:00:00+03:00", 0),
        (f"F-{other_role.id}", None, None, 0),
        (f"F-{newer.id}", None, None, 1),
    ]
    now = {n.id for n in in_force(campus, catalog, card["id"], at=_t("2026-12-06T09:00:00+03:00"))}
    assert now == {f"F-{other_role.id}", f"F-{newer.id}"}, "another role's note is never superseded"
    assert not _violations(campus, catalog)
    assert verify(campus).ok


# --- 3. Conflict -------------------------------------------------------------------------------------


def test_a_different_roles_confirm_keeps_the_card_new_in_conflict_with_both_notes(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    expected = _note("expect", card, 1)
    apply(campus, catalog, expected)
    build_cards(campus, catalog, at=_t("2026-12-03T10:00:00+03:00"))
    assert _card(campus, catalog, card["id"])["state"] == "suppressed"

    confirm = _note("confirm", card, 2, role=ENGINEER, at="2026-12-03T11:00:00+03:00")
    apply(campus, catalog, confirm)
    build_cards(campus, catalog, at=_t("2026-12-03T12:00:00+03:00"))
    shown = _card(campus, catalog, card["id"])
    assert shown["state"] == "new"
    assert shown["flags"] == {
        "suppressed_by": None,
        "rank_lowered_by": None,
        "conflict": True,
        "review_due": False,
    }
    assert [(n["id"], n["kind"], n["by_role"]) for n in shown["notes"]] == [
        (f"F-{expected.id}", "expected", FM),
        (f"F-{confirm.id}", "confirm", ENGINEER),
    ]


# --- 4. Review due -----------------------------------------------------------------------------------


def test_on_the_review_day_the_card_returns_with_review_due(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    note = _note("expect", card, 1, review_at="2026-12-20")
    apply(campus, catalog, note)
    build_cards(campus, catalog, at=_t("2026-12-19T23:59:00+03:00"))
    assert _card(campus, catalog, card["id"])["state"] == "suppressed"

    build_cards(campus, catalog, at=_t("2026-12-20T00:00:00+03:00"))
    back = _card(campus, catalog, card["id"])
    assert (back["state"], back["flags"]["review_due"], back["flags"]["suppressed_by"]) == ("new", True, None)
    assert [(n["id"], n["text"], n["review_at"]) for n in back["notes"]] == [
        (f"F-{note.id}", "expect note 1.", "2026-12-20")
    ]
    assert back["updated_at"] == "2026-12-20T00:00:00+03:00"


# --- 5. Safety floor ---------------------------------------------------------------------------------


def test_an_expected_note_on_a_safety_floor_rule_lowers_the_rank_and_never_suppresses(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_too_cold")
    campus.execute(
        "MATCH (r:Rule {id: $rule}) SET r.safety_floor = true", {"rule": "zone_too_cold"}
    ).consume()
    total = len(read_cards(campus, catalog))
    note = _note("expect", card, 1)
    apply(campus, catalog, note)
    build_cards(campus, catalog, at=_t("2026-12-03T10:00:00+03:00"))

    lowered = _card(campus, catalog, card["id"])
    assert lowered["state"] == "new", "a note never hides a safety-floor card"
    assert lowered["flags"]["rank_lowered_by"] == f"F-{note.id}"
    assert lowered["flags"]["suppressed_by"] is None
    assert lowered["rank"] == card["rank"] + total
    unlowered = [c["rank"] for c in read_cards(campus, catalog) if c["flags"]["rank_lowered_by"] is None]
    assert max(unlowered) < lowered["rank"], "it ranks after every card no note lowered"

    # Try to suppress it anyway, through memory's own write: the statement refuses.
    forced = catalog.get("card_memory")
    attempt = {
        "card": card["id"],
        "at": "2026-12-03T10:05:00+03:00",
        "suppressed_by": f"F-{note.id}",
        "rank_lowered_by": None,
        "conflict": False,
        "review_due": False,
        "note_ids": [f"F-{note.id}"],
    }
    assert set(attempt) == set(forced.params)
    assert not campus.execute(forced.statement, attempt).fetchall()
    assert _card(campus, catalog, card["id"])["state"] == "new"
    assert recall(campus, catalog, card["id"], at=_t("2026-12-04T09:00:00+03:00")).suppressed_by is None
    assert not _violations(campus, catalog)

    campus.execute(
        "MATCH (c:InboxItem {id: $card}) SET c.state = 'suppressed', c.suppressed_by = $note",
        {"card": card["id"], "note": f"F-{note.id}"},
    ).consume()
    assert _violations(campus, catalog) == {"check_safety_floor_never_suppressed": 1}, "the check sees it"


# --- 6. Retract and the audit view -------------------------------------------------------------------


def test_retract_reopens_the_card_while_the_earlier_view_still_shows_the_suppression(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    note = _note("expect", card, 1)
    apply(campus, catalog, note)
    build_cards(campus, catalog, at=_t("2026-12-03T10:00:00+03:00"))
    assert _card(campus, catalog, card["id"])["state"] == "suppressed"

    retract = parse(
        {"id": "cmd-retract-1", "kind": "retract", "target": f"F-{note.id}", "role": FM}
        | {"at": "2026-12-05T09:00:00+03:00", "reason": "The booking was cancelled."}
    )
    retracted = apply(campus, catalog, retract)
    assert card["id"] in retracted.row["reopened"]
    assert _card(campus, catalog, card["id"])["state"] == "new"
    assert _provenance(campus, f"F-{note.id}")[1] == [f"{retracted.event.id} feedback_retracted"]

    earlier, now = _t("2026-12-04T09:00:00+03:00"), _t("2026-12-06T09:00:00+03:00")
    assert recall(campus, catalog, card["id"], at=earlier).suppressed_by == f"F-{note.id}"
    assert not recall(campus, catalog, card["id"], at=earlier, known_at=now).suppressed
    assert not recall(campus, catalog, card["id"], at=now).suppressed

    build_cards(campus, catalog, at=now)
    after = _card(campus, catalog, card["id"])
    assert (after["state"], after["flags"]["suppressed_by"], after["notes"]) == ("new", None, [])
    closed = campus.execute(
        "MATCH (f:Feedback {id: $id}) RETURN f.closed_reason AS reason", {"id": f"F-{note.id}"}
    ).fetchall()
    assert closed[0]["reason"] == "retracted", "the note stays in the graph"
    assert verify(campus).ok


# --- 7. The catalogue read ---------------------------------------------------------------------------


def test_feedback_in_force_reads_a_subjects_notes_as_of_a_time(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    apply(campus, catalog, _note("expect", card, 1, valid_to="2026-12-10T00:00:00+03:00"))
    apply(campus, catalog, _note("note", card, 2, rule_ids=["zone_too_cold"]))
    query = catalog.get("agent_feedback_in_force")

    def rows(subject: str | None, at: str, known_at: str | None = None) -> list[str]:
        params = {"subject": subject, "at": at, "known_at": known_at, "limit": 100}
        return [f"{r['card']} {r['feedback']}" for r in run(campus, query, params)]

    one = f"{card['id']} F-cmd-expect-1"
    assert rows(card["id"], "2026-12-05T09:00:00+03:00") == [one], "a note for another rule does not apply"
    assert one in rows(None, "2026-12-05T09:00:00+03:00")
    assert rows(card["id"], "2026-12-03T08:59:00+03:00") == [], "not yet in force"
    assert rows(card["id"], "2026-12-10T00:00:00+03:00") == [], "valid_to has passed"
    assert rows(card["id"], "2026-12-05T09:00:00+03:00", "2026-12-02T09:00:00+03:00") == [], "not yet known"


def test_a_note_naming_a_rule_the_graph_does_not_have_is_refused(
    campus: relate.Connection, catalog: Catalog
) -> None:
    """Without the refusal it would silence no rule, which means every rule of its place."""
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    typo = _note("expect", card, 1, rule_ids=["zone_overcooled_unscheduledd"])
    with pytest.raises(CommandRefusedError, match="no rule zone_overcooled_unscheduledd"):
        apply(campus, catalog, typo)
    assert not campus.execute("MATCH (f:Feedback) RETURN f.id LIMIT 1").fetchall()


def test_python_passes_date_times_and_the_browser_text_with_the_same_rows(
    campus: relate.Connection, catalog: Catalog
) -> None:
    """The read binds each time once, at its top: a date-time (Python) and text (WASM) both work."""
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    apply(campus, catalog, _note("expect", card, 1))
    apply(campus, catalog, _note("expect", card, 2, at="2026-12-04T09:00:00+03:00"))
    query = catalog.get("agent_feedback_in_force")
    # Now, and the audit view in another offset: as known before the second note superseded the first.
    times = (("2026-12-05T09:00:00+03:00", None), ("2026-12-05T09:00:00+03:00", "2026-12-04T05:00:00+00:00"))
    for at, known in times:
        text = {"subject": None, "at": at, "known_at": known, "limit": 100}
        typed = text | {"at": _t(at), "known_at": None if known is None else _t(known)}
        as_text = [dict(r) for r in run(campus, query, text)]
        assert as_text, f"no rows at {at}"
        assert as_text == [dict(r) for r in run(campus, query, typed)]


def test_the_in_force_read_seeks_each_place_and_touches_only_its_notes(
    campus: relate.Connection, catalog: Catalog
) -> None:
    """The read starts from the cards and seeks each place by its key: no scan of every note."""
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    for n in range(1, 6):
        apply(campus, catalog, _note("expect", card, n, at=f"2026-12-0{n + 2}T09:00:00+03:00"))
    statement = catalog.get("agent_feedback_in_force").statement
    params = {"subject": None, "at": _t("2026-12-08T09:00:00+03:00"), "known_at": None, "limit": 100}
    cursor = campus.execute("PROFILE " + statement, params)
    assert cursor.fetchall()
    operators: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        operators.append(f"{node['operator']} {node.get('details') or ''}")
        for child in node.get("children", []):
            walk(child)

    walk(cursor.consume().plan["root"])
    assert any(op.startswith("NodeByLabelSeek") and "Addressable(id)" in op for op in operators), operators
    assert not any("Scan" in op and ":Feedback" in op for op in operators), operators


# --- 8. What a suppressed card says ------------------------------------------------------------------


def test_a_suppressed_card_says_who_when_why_and_until_when(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    note = _note("expect", card, 1, valid_to="2026-12-31T00:00:00+03:00", reason="Booked for exams.")
    apply(campus, catalog, note)
    build_cards(campus, catalog, at=_t("2026-12-04T09:00:00+03:00"))

    cards = read_cards(campus, catalog)
    for each in cards:
        CARD_SCHEMA.validate(each)
    shown = next(c for c in cards if c["id"] == card["id"])
    assert shown["state"] == "suppressed"
    assert shown["flags"]["suppressed_by"] == f"F-{note.id}"
    assert shown["notes"] == [
        {
            "id": f"F-{note.id}",
            "kind": "expected",
            "text": "Booked for exams.",
            "by_role": FM,
            "scope": "zone",
            "about": card["where"]["zone"],
            "recorded_at": T0,
            "valid_to": "2026-12-31T00:00:00+03:00",
            "review_at": None,
            "closed_reason": None,
        }
    ]


# --- 9. Provenance and the trail ---------------------------------------------------------------------


def test_every_note_comes_from_exactly_one_event_and_the_check_sees_a_missing_link(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    written = [
        apply(campus, catalog, command)
        for command in (
            _note("expect", card, 1),
            _note("confirm", card, 2, role=ENGINEER, at="2026-12-03T10:00:00+03:00"),
            _note("expect", card, 3, at="2026-12-03T11:00:00+03:00"),
            _note("note", card, 4, at="2026-12-03T12:00:00+03:00", scope="building"),
        )
    ]
    apply(
        campus,
        catalog,
        parse(
            {"id": "cmd-retract-2", "kind": "retract", "target": "F-cmd-confirm-2", "role": ENGINEER}
            | {"at": "2026-12-03T13:00:00+03:00", "reason": "Checked on site: it was the booking."}
        ),
    )
    links = campus.execute(
        "MATCH (f:Feedback) RETURN f.id AS note, f.closed_reason AS reason, "
        "COLLECT { MATCH (f)-[:FROM]->(e:LedgerEvent) RETURN e.id } AS source, "
        "COUNT { (f)-[:CLOSED_BY]->(:LedgerEvent) } AS closed ORDER BY note"
    ).fetchall()
    assert [(r["note"], r["source"], r["reason"], r["closed"]) for r in links] == [
        ("F-cmd-confirm-2", [written[1].event.id], "retracted", 1),
        ("F-cmd-expect-1", [written[0].event.id], "superseded", 1),
        ("F-cmd-expect-3", [written[2].event.id], None, 0),
        ("F-cmd-note-4", [written[3].event.id], None, 0),
    ]
    assert not _violations(campus, catalog)
    assert verify(campus).ok, "the links add nothing the hash chain covers"

    campus.execute("MATCH (:Feedback {id: 'F-cmd-note-4'})-[r:FROM]->() DELETE r").consume()
    campus.execute(
        "MATCH (f:Feedback {id: 'F-cmd-expect-3'}), (e:LedgerEvent {id: $e}) CREATE (f)-[:CLOSED_BY]->(e)",
        {"e": written[0].event.id},
    ).consume()
    problems = [dict(r) for r in campus.execute(catalog.get("check_feedback_provenance").statement)]
    assert sorted(p["feedback"] for p in problems) == ["F-cmd-expect-3", "F-cmd-note-4"]


def test_the_trail_says_why_a_card_is_quiet_down_the_supersession_chain(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _zone_card(campus, catalog, "zone_overcooled_unscheduled")
    events = [
        apply(campus, catalog, _note("expect", card, n, at=f"2026-12-0{n + 2}T09:00:00+03:00")).event
        for n in (1, 2, 3)
    ]
    build_cards(campus, catalog, at=_t("2026-12-06T09:00:00+03:00"))
    assert _card(campus, catalog, card["id"])["state"] == "suppressed"

    trail = catalog.get("agent_memory_trail")
    [row] = [dict(r) for r in run(campus, trail, {"card": card["id"], "limit": 10})]
    assert (row["state"], row["effect"], row["note"]["id"], row["note"]["by_role"]) == (
        "suppressed",
        "suppresses",
        "F-cmd-expect-3",
        FM,
    )
    assert row["source"]["id"] == events[2].id and row["source"]["hash"] == events[2].hash
    assert row["about"]["id"] == card["where"]["zone"] and row["silences"] == [card["finding"]["rule"]]
    assert [(o["id"], o["superseded_by"], o["source"]) for o in row["superseded"]] == [
        ("F-cmd-expect-2", "F-cmd-expect-3", events[1].id),
        ("F-cmd-expect-1", "F-cmd-expect-2", events[0].id),
    ], "the chain is walked newest first, each note with the event it came from"
    assert [(h["kind"], h["id"], h["rel"], h["from"]) for h in row["path"]] == [
        ("InboxItem", card["id"], None, None),
        ("Feedback", "F-cmd-expect-3", "suppresses", card["id"]),
        ("Zone", card["where"]["zone"], "ABOUT", "F-cmd-expect-3"),
        ("Rule", card["finding"]["rule"], "SILENCES", "F-cmd-expect-3"),
        ("LedgerEvent", events[2].id, "FROM", "F-cmd-expect-3"),
        ("Feedback", "F-cmd-expect-2", "SUPERSEDES", "F-cmd-expect-3"),
        ("LedgerEvent", events[1].id, "FROM", "F-cmd-expect-2"),
        ("Feedback", "F-cmd-expect-1", "SUPERSEDES", "F-cmd-expect-2"),
        ("LedgerEvent", events[0].id, "FROM", "F-cmd-expect-1"),
    ]
    other = next(c for c in read_cards(campus, catalog) if not c["notes"])
    assert not run(campus, trail, {"card": other["id"], "limit": 10}), "a card no note touched has no trail"


# --- 10. The store checks ----------------------------------------------------------------------------


@pytest.mark.parametrize("store", sorted((REPO / "stores").glob("*.rl")), ids=lambda p: p.stem)
def test_the_memory_checks_pass_on_every_store(store: Path, catalog: Catalog) -> None:
    db = relate.connect(str(store), read_only=True)
    try:
        assert not _violations(db, catalog)
    finally:
        db.close()
