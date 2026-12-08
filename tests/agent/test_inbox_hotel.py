"""The hotel's inbox: one card per cause, written by the hotel build's last hook.

The committed hotel bundle is read only; a test that writes works on a copy. Every finding is on
exactly one card, the open cards come first with the safety floors on top, a card that groups
guest rooms reaches every one of them through its edges, and the commands the campus uses work
on such a card: preview, approve, then undo, each written to the ledger.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
from jsonschema import Draft202012Validator

from barid.agent.audit import events, verify
from barid.agent.build import ledger_from_sessions, write_hotel_inbox_cards
from barid.agent.commands import apply, approval_effect, parse, preview, undo
from barid.agent.guard import READ_CYPHER
from barid.agent.inbox import InboxCard, read_cards
from barid.agent.ledger import judgment_id
from barid.agent.mcp import McpExecutor
from barid.agent.runner import run_session
from barid.agent.session import SessionRecord, save_session
from barid.agent.settings import QUERIES, SESSIONS, AgentSettings
from barid.catalog import Catalog
from barid.fdd.estimate import CHECKED_ROOM_RULES, RECOVERY_HOURS, ROOM_RULES
from barid.fdd.hotel_cards import after_checkout
from barid.fdd.hotel_rules import UNSOLD_EXHAUST_REPAIR
from barid.paths import BuildContext
from barid.store import clone

REPO = Path(__file__).resolve().parents[2]
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"
FIXTURE = Path(__file__).parent / "fixtures" / "inbox_hotel.json"
UPDATE = os.environ.get("BARID_UPDATE_FIXTURES") == "1"
CARD_SCHEMA = Draft202012Validator(
    json.loads((REPO / "queries" / "contract" / "inbox_card.schema.json").read_text(encoding="utf-8"))
)
AT = "2026-12-03T09:00:00+03:00"
needs_relate = pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not on PATH")
MOST_OPEN = 15
"""The open cards a hotel's inbox may show: single digits or the low teens, never one per room."""

_COVERED = """
MATCH (f:Finding)
RETURN f.id AS finding, COLLECT { MATCH (c:InboxItem)-[:RAISED_FOR|COVERS]->(f) RETURN c.id LIMIT 5 } AS cards
ORDER BY finding
"""
_CARDS = """
MATCH (c:InboxItem)
RETURN c.id AS id, properties(c) AS card,
       COLLECT { MATCH (c)-[r]->(x) RETURN type(r) + ' ' + x.id AS hop ORDER BY hop } AS out
ORDER BY id
"""


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


def _bundle() -> Path:
    if not HOTEL.exists():
        pytest.skip("qa-doh-hotel not built")
    return HOTEL


@pytest.fixture(scope="module")
def shipped() -> Iterator[relate.Connection]:
    """The committed hotel bundle, read only."""
    db = relate.connect(str(_bundle()), read_only=True)
    yield db
    db.close()


@pytest.fixture
def hotel(tmp_path: Path) -> Iterator[relate.Connection]:
    """A writable copy of the hotel bundle."""
    copy = tmp_path / "hotel.rl"
    shutil.copyfile(_bundle(), copy)
    db = relate.connect(str(copy))
    yield db
    db.close()


def _json(value: object) -> Any:
    return json.loads(json.dumps(value))


def _grouped(cards: list[InboxCard]) -> InboxCard:
    """The first open card about something its rooms share."""
    return next(c for c in cards if c["finding"]["status"] == "open" and c["where"].get("shared"))


def _rooms(db: relate.Connection, catalog: Catalog, card: str) -> list[dict[str, Any]]:
    query = catalog.get("fdd_room_findings")
    return [dict(r) for r in db.execute(query.statement, {"card": card, "limit": 5000}).fetchall()]


def _state(db: relate.Connection, card: str) -> str:
    return str(db.execute("MATCH (c:InboxItem {id: $c}) RETURN c.state AS s", {"c": card}).fetchall()[0]["s"])


def _session(db: relate.Connection, catalog: Catalog, cards: list[InboxCard]) -> dict[str, Any]:
    """Approve the first grouped card on a copy, then undo it: what the fixture records."""
    card = _grouped(cards)
    approval = parse(
        {"id": "cmd-h001", "kind": "approve", "target": card["id"], "role": "facility-manager", "at": AT}
    )
    back = undo(
        approval, role="engineer", at="2026-12-03T10:00:00+03:00", reason="The floor's controller was reset."
    )
    after = []
    for command in (approval, back):
        apply(db, catalog, command)
        after.append(next(c for c in _json(read_cards(db, catalog)) if c["id"] == card["id"]))
    return {"cards": _json(cards), "commands": [approval.payload(), back.payload()], "cards_after": after}


def test_the_hotel_ships_the_fixture_cards(
    shipped: relate.Connection, hotel: relate.Connection, catalog: Catalog
) -> None:
    cards = read_cards(shipped, catalog)
    for card in _json(cards):
        errors = [f"{list(e.absolute_path)}: {e.message}" for e in CARD_SCHEMA.iter_errors(card)]
        assert not errors, f"{card['id']}: {errors[:5]}"
    session = _session(hotel, catalog, cards)
    if UPDATE:
        FIXTURE.write_text(json.dumps(session, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    assert session == json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_every_finding_is_on_exactly_one_card(shipped: relate.Connection, catalog: Catalog) -> None:
    rows = shipped.execute(_COVERED).fetchall()
    assert rows and all(len(r["cards"]) == 1 for r in rows), [
        r["finding"] for r in rows if len(r["cards"]) != 1
    ]
    assert not shipped.execute(catalog.get("check_one_card_per_finding").statement).fetchall()
    cards = read_cards(shipped, catalog)
    assert len(cards) < len(rows) / 10, "a cause, not a room, is what a card is about"


def test_open_cards_come_first_with_the_safety_floors_on_top(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    cards = read_cards(shipped, catalog)
    still = [c for c in cards if c["finding"]["status"] == "open"]
    assert 0 < len(still) <= MOST_OPEN
    assert cards[: len(still)] == still, "an open card is never ranked below an ended one"
    floors = [c["finding"]["safety_floor"] for c in still]
    assert floors == sorted(floors, reverse=True), "a safety floor is never below a waste card"
    for card in cards:
        value = card["value"]
        assert value["basis"] in {"estimate", "none"} and value["simulated"] is True
        assert value["kwh"] is None or value["kwh"] >= 1, "no estimate of zero"
        assert (value["basis"] == "none") == bool(value["note"] and value["kwh"] is None)
        if card["finding"]["safety_floor"]:
            assert value["basis"] == "none", "a safety floor is never argued by its saving"


_EPISODE = """
MATCH (c:InboxItem {id: $card})-[:RAISED_FOR]->(lead:Finding)
MATCH (c)-[:RAISED_FOR|COVERS]->(f:Finding)
WITH lead, min(f.first_seen) AS first, max(f.last_seen) AS last
RETURN toString(first) AS first, toString(last) AS last, first < lead.first_seen AS earlier
"""


def test_a_grouped_card_runs_from_its_episode_start_not_its_representative_finding(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    earlier = []
    for card in read_cards(shipped, catalog):
        row = shipped.execute(_EPISODE, {"card": card["id"]}).fetchall()[0]
        assert (card["finding"]["first_seen"], card["finding"]["last_seen"]) == (row["first"], row["last"])
        if row["earlier"]:
            earlier.append(card["title"])
    assert earlier, "on a grouped card the episode starts before its representative finding"


def test_a_room_card_is_sized_against_peer_rooms_only_where_the_check_held(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    rooms = [c for c in read_cards(shipped, catalog) if c["where"].get("rooms")]
    checked = [c for c in rooms if c["finding"]["rule"] in CHECKED_ROOM_RULES]
    sized = [c for c in checked if c["value"]["basis"] == "estimate"]
    assert sized, "the setback the twin check held carries a number on its main card"
    for card in sized:
        value = card["value"]
        assert value["source"] is None, card["title"]
        note = str(value["note"])
        assert note.startswith("No meter sees a guest room. Each time a guest was out"), note
        assert ", the median)" in note and f"the {RECOVERY_HOURS} hours after" in note
        assert "HTL-RISER-" in note, "the fan coils are calibrated to their riser's meter"
        assert value["low"] is not None and value["high"] is not None
        assert value["low"] <= (value["kwh"] or 0.0) <= value["high"]
        running = card["finding"]["status"] == "open"
        assert str(value["period"]).startswith("per year" if running else "the episode")
    unchecked = [c for c in rooms if c["finding"]["rule"] in ROOM_RULES - CHECKED_ROOM_RULES]
    assert unchecked
    for card in unchecked:
        value = card["value"]
        assert value["basis"] == "none" and value["kwh"] is None, card["title"]
        assert str(value["note"]).startswith("No saving estimated: "), value["note"]
    for card in rooms:
        if card["finding"]["safety_floor"]:
            assert card["value"]["basis"] == "none", "a safety floor is never argued by a saving"


_FINDINGS = """
MATCH (c:InboxItem {id: $card})-[:RAISED_FOR|COVERS]->(f:Finding) RETURN f.id AS id ORDER BY id LIMIT 10000
"""


def test_a_humid_room_after_a_check_out_names_its_likely_cause_and_leads_with_its_repair(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    humid = [c for c in read_cards(shipped, catalog) if c["finding"]["rule"] == "guest_room_humidity_high"]
    lead = UNSOLD_EXHAUST_REPAIR.split("{place}", 1)[0]
    named = 0
    for card in humid:
        ids = [str(r["id"]) for r in shipped.execute(_FINDINGS, {"card": card["id"]}).fetchall()]
        counts = after_checkout(shipped, ids)
        assert counts.findings == len(ids) >= counts.unsold >= counts.after_checkout
        says = "the night after a check-out" in card["summary"]
        assert says == (counts.most and not card["where"].get("shared")), card["title"]
        assert card["recommended_action"].startswith(lead) == says, card["recommended_action"]
        assert card["value"]["basis"] == "none", "a safety floor is never argued by a saving"
        named += says
    assert named, "the rooms humid after check-out say so: the card is not hidden, the threshold not moved"


def test_a_room_card_promises_to_watch_its_finding_not_to_measure_a_meter(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    cards = read_cards(shipped, catalog)
    rooms = [c for c in cards if c["where"].get("rooms")]
    assert rooms
    for card in rooms:
        text = card["effect_text"]
        assert "watches whether the finding stops" in text and "measuring" not in text, text
    metered = [c for c in cards if c["where"]["unit"] and c["value"]["basis"] == "estimate"]
    assert metered and all("measuring" in c["effect_text"] for c in metered)
    for card in (rooms[0], metered[0]):
        command = parse(
            {"id": "cmd-h900", "kind": "approve", "target": card["id"], "role": "facility-manager", "at": AT}
        )
        assert approval_effect(shipped, command) == card["effect_text"], "the preview says what the card says"


def test_a_grouped_card_reaches_every_room_through_its_edges(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    card = _grouped(read_cards(shipped, catalog))
    where = card["where"]
    rows = _rooms(shipped, catalog, card["id"])
    assert {r["card"] for r in rows} == {card["id"]}
    assert card["finding"]["id"] in {r["id"] for r in rows}
    zones = {r["zone"] for r in rows}
    assert where.get("rooms") == len(zones)
    assert where.get("rooms_open") == len({r["zone"] for r in rows if r["status"] == "open"})
    levels = {r["floor"]: r["level"] for r in rows}
    assert where.get("floors") == sorted(levels, key=lambda f: (levels[f], f))
    assert sorted(where["zones"]) == sorted(zones)
    assert set(where.get("room_names", [])) <= {r["room"] for r in rows}
    assert card["title"].startswith(f"{where['place']}: {len(zones)} rooms ")


def test_every_grouped_card_lists_draws_and_dates_all_its_rooms(
    shipped: relate.Connection, catalog: Catalog
) -> None:
    """No card is cut short: its zones, and the path Review draws for it, hold every room the graph
    gives it (``RAISED_FOR`` and ``COVERS`` findings, then ``ON``), each room by its own fan coil, and
    the path's finding step spans all its findings, so it starts the day the card was opened."""
    path = catalog.get("web_today_path").statement
    grouped = [c for c in read_cards(shipped, catalog) if (c["where"].get("rooms") or 0) > 1]
    assert max(c["where"].get("rooms") or 0 for c in grouped) > 50, "a card above the old cap of 50 rooms"
    for card in grouped:
        rows = _rooms(shipped, catalog, card["id"])
        zones = sorted({r["zone"] for r in rows})
        assert sorted(card["where"]["zones"]) == zones, card["id"]
        steps = {s["kind"]: dict(s) for s in shipped.execute(path, {"card": card["id"]}).fetchall()}
        assert steps["Zone"]["ids"] == zones, card["id"]
        assert sorted(steps["FCU"]["ids"]) == sorted(f"{z}-FCU" for z in zones), "each room's own fan coil"
        assert steps["Rooms"]["detail"]["rooms"] == card["where"].get("rooms")
        found = steps["Finding"]
        assert sorted(found["ids"]) == sorted({r["id"] for r in rows}), "every finding the card stands for"
        assert found["detail"]["findings"] == len(rows)
        # The dates Review shows for the card ("Found ...") and for its finding step are one span.
        assert found["detail"]["first_seen"] == card["finding"]["first_seen"]
        assert found["detail"]["last_seen"] == card["finding"]["last_seen"]


def test_a_grouped_card_is_approved_on_every_room_then_undone(
    hotel: relate.Connection, catalog: Catalog
) -> None:
    card = _grouped(read_cards(hotel, catalog))
    zones = {r["zone"] for r in _rooms(hotel, catalog, card["id"])}
    chain = events(hotel)
    approval = parse(
        {"id": "cmd-h001", "kind": "approve", "target": card["id"], "role": "facility-manager", "at": AT}
    )
    shown = preview(hotel, catalog, approval)
    assert shown.refused is None
    assert shown.lines[0].startswith(f"{card['id']} ({card['title']}) moves from new to approved")
    assert events(hotel) == chain, "the preview is rolled back"

    applied = apply(hotel, catalog, approval)
    assert applied.event.kind == "decided" and _state(hotel, card["id"]) == "approved"
    applied_to = hotel.execute(
        "MATCH (:Decision {id: 'D-cmd-h001'})-[:AUTHORISES]->(w:Intervention)-[:APPLIED_TO]->(z) "
        "RETURN collect(z.id) AS zones",
    ).fetchall()[0]["zones"]
    assert set(applied_to) == zones, "the work order is applied to every room of the card"

    back = undo(approval, role="engineer", at="2026-12-03T10:00:00+03:00", reason="Wrong floor.")
    assert "approval D-cmd-h001 is superseded and kept" in preview(hotel, catalog, back).text()
    apply(hotel, catalog, back)
    assert _state(hotel, card["id"]) == "new"
    assert [e.kind for e in events(hotel)[len(chain) :]] == ["decided", "decided"]
    assert verify(hotel).ok
    for check in catalog.of_kind("checks"):
        assert not hotel.execute(check.statement).fetchall(), check.id


_FRESH_BUILD = (
    "MATCH (n) WHERE n:InboxItem OR n:Decision OR n:Feedback OR n:LedgerEvent OR n:Bundle DETACH DELETE n"
)
"""What a store holds before its inbox hook first runs in a build: no cards, no people's decisions
or notes, no chain, and no Bundle node (the registry stamps it last)."""


@pytest.mark.xfail(
    strict=True,
    reason="the ballroom card's approval set its judgment's intervention INT-bece1d7d901b to approved; "
    "the inbox hook alone, run again, reads it as an open work order the card joins, while the build "
    "(ledger hook first, which writes the intervention as proposed) says it opens one",
)
@pytest.mark.parametrize("strip", [False, True])
def test_running_the_hook_again_writes_the_same_cards(tmp_path: Path, *, strip: bool) -> None:
    db = relate.connect(str(_bundle()), read_only=True)
    try:
        before = [dict(r) for r in db.execute(_CARDS).fetchall()]
    finally:
        db.close()
    work = tmp_path / "qa-doh-hotel.rl"
    shutil.copyfile(_bundle(), work)
    if strip:
        # From no inbox at all: the cards go, and with them what people did on them, the work orders
        # their approvals opened and the chain that recorded it, as before the hook first ran.
        db = relate.connect(str(work))
        db.execute(_FRESH_BUILD).consume()
        db.close()
    write_hotel_inbox_cards(
        BuildContext(store_id="qa-doh-hotel", root=REPO, work_dir=work, data_dir=tmp_path)
    )
    db = relate.connect(str(work), read_only=True)
    try:
        assert [dict(r) for r in db.execute(_CARDS).fetchall()] == before
        assert verify(db).ok
    finally:
        db.close()


# --------------------------------------------------------------------------- the hotel's own judgments

_HOTEL_LABEL = "stores/qa-doh-hotel.rl"


def _hotel_session(store: Path, catalog: Catalog, scripted: Callable[..., Any]) -> SessionRecord:
    """A scripted session (no model) on the hotel's first open unit card's finding, recorded on ``store``.

    A unit's card, not a guest room's: a card that groups rooms keeps the rule's words, since one
    judgment about one room does not speak for the rest.
    """
    db = relate.connect(str(store), read_only=True)
    try:
        row = db.execute(
            "MATCH (c:InboxItem {state: 'new'})-[:RAISED_FOR]->(f:Fault)-[:ON]->(e) WHERE NOT e:Zone "
            "RETURN f.id AS fault, e.id AS on ORDER BY c.rank, f.id LIMIT 1"
        ).fetchall()[0]
        fault, on = str(row["fault"]), str(row["on"])
        report = {
            "building": "QA-DOH-HTL",
            "summary": "s",
            "open_questions": [],
            "findings": [
                {
                    "claim": f"{on} has a running fault.",
                    "fault_ids": [fault],
                    "entity_ids": [on],
                    "evidence": [{"query_id": "agent_fault_detail", "params": {"fault": fault}}],
                    "recommended_action": "Check it tonight.",
                    "estimate_id": None,
                    "confidence": 0.7,
                }
            ],
        }
        model = scripted(
            [(READ_CYPHER, {"statement": "agent_fault_detail", "parameters": {"fault": fault}})], report
        )

        async def record() -> SessionRecord:
            async with McpExecutor.open(store) as executor:
                model.executor = executor
                return await run_session(
                    f"What is wrong with {on}?",
                    store=store,
                    db=db,
                    catalog=catalog,
                    settings=AgentSettings(),
                    backend=model,
                    question_id="h1",
                )

        return asyncio.run(record()).model_copy(update={"store": _HOTEL_LABEL})
    finally:
        db.close()


@needs_relate
def test_the_hotel_ledger_holds_the_judgments_recorded_on_the_hotel_and_no_decision(
    tmp_path: Path, *, catalog: Catalog, scripted: Callable[..., Any]
) -> None:
    """A session recorded on the hotel writes its judgment there, on an open card; a campus one does not."""
    root = tmp_path / "repo"
    (root / "stores").mkdir(parents=True)
    recorded = root / _HOTEL_LABEL
    shutil.copyfile(_bundle(), recorded)
    hotel = _hotel_session(recorded, catalog, scripted)
    sessions = tmp_path / "sessions"
    save_session(hotel, sessions)
    shutil.copy(SESSIONS / "s1.json", sessions / "s1.json")  # recorded on the campus snapshot

    work = clone(_bundle(), tmp_path / "work")  # a build's working folder, as the hook gets it
    db = relate.connect(str(work))  # which holds no inbox, decision or chain yet
    db.execute(_FRESH_BUILD).consume()
    db.close()
    counts = ledger_from_sessions(
        work, sessions, label=_HOTEL_LABEL, root=root, approvals=None, own_only=True
    )
    assert counts == {"Judgment": 1, "QueryRun": 1, "agent_sessions": 1, "agent_sessions_stale": 0}
    write_hotel_inbox_cards(
        BuildContext(store_id="qa-doh-hotel", root=REPO, work_dir=work, data_dir=tmp_path)
    )

    jid = judgment_id(hotel.id, 0, hotel.diagnosis.findings[0].claim)
    db = relate.connect(str(work), read_only=True)
    try:
        [card] = [c for c in read_cards(db, catalog) if c.get("judgment") == jid]
        assert card["state"] == "new" and card["text_source"] == "model"
        # The decisions are what people did: the standing approval, and the chief engineer's approval
        # of the ballroom card after h2's answer; no session's judgment is approved or graded here.
        decisions = sorted(
            str(r["id"]) for r in db.execute("MATCH (d:Decision) RETURN d.id AS id").fetchall()
        )
        assert decisions == ["D-approve-htl-ballroom-schedule", "D-approve-htl-upper-setback"]
        graded = "MATCH (j:Judgment) WHERE j.graded_at IS NOT NULL RETURN count(j) AS n"
        assert db.execute(graded).fetchall()[0]["n"] == 0
        kinds = [e.kind for e in events(db)]
        # Two decisions: the standing approval and the ballroom approval after h2's answer.
        assert kinds.count("judgment_written") == 1 and kinds.count("decided") == 2 and "graded" not in kinds
        assert verify(db).ok
    finally:
        db.close()
