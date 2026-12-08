"""Commands: the shared statements applied from Python, with preview, diff, undo and the ledger.

Every test writes to a scratch copy of the 2026 campus bundle with its cards rebuilt by the
current code; the committed bundle is never opened for writing.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
from jsonschema import Draft202012Validator

from barid.agent.audit import events, head, verify
from barid.agent.commands import (
    DECISION_KINDS,
    REASON_CODES,
    REVIEW_DAYS,
    Command,
    CommandError,
    CommandRefusedError,
    apply,
    approval_effect,
    card_for,
    diff,
    expect_from,
    parse,
    preview,
    statement_for,
    undo,
)
from barid.agent.inbox import InboxCard, build_cards, read_cards
from barid.catalog import Catalog

REPO = Path(__file__).resolve().parents[2]
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"
COMMAND_SCHEMA = Draft202012Validator(
    json.loads((REPO / "queries" / "contract" / "command.schema.json").read_text(encoding="utf-8"))
)
AT = "2026-12-03T09:00:00+03:00"


@pytest.fixture
def campus(tmp_path: Path, catalog: Catalog) -> Iterator[relate.Connection]:
    if not CAMPUS.exists():
        pytest.skip("campus store not built")
    copy = tmp_path / "campus.rl"
    shutil.copyfile(CAMPUS, copy)
    db = relate.connect(str(copy))
    build_cards(db, catalog)
    yield db
    db.close()


def _cards(db: relate.Connection, catalog: Catalog) -> list[InboxCard]:
    return read_cards(db, catalog)


def _command(kind: str, target: str, n: int = 1, **keys: Any) -> Command:
    return parse(
        {"id": f"cmd-{kind}-{n}", "kind": kind, "target": target, "role": "facility-manager", "at": AT} | keys
    )


def _size(db: relate.Connection) -> tuple[int, int]:
    nodes = db.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"]
    rels = db.execute("MATCH ()-[r]->() RETURN count(r) AS n").fetchall()[0]["n"]
    return int(nodes), int(rels)


def _state(db: relate.Connection, card: str) -> str:
    return str(db.execute("MATCH (c:InboxItem {id: $c}) RETURN c.state AS s", {"c": card}).fetchall()[0]["s"])


# --- The contract ------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [None, "bored"])
def test_a_dismissal_without_a_pick_list_reason_code_is_refused(code: str | None) -> None:
    data = {"id": "cmd-1", "kind": "dismiss", "target": "C-x", "role": "facility-manager", "at": AT}
    data |= {} if code is None else {"reason_code": code}
    with pytest.raises(CommandError, match="pick-list" if code is None else "reason_code"):
        parse(data)
    assert not COMMAND_SCHEMA.is_valid(data), "the contract refuses it too"


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "approve", "target": "F-cmd-1"},
        {"kind": "withdraw", "target": "C-x"},
        {"kind": "note", "target": "C-x", "reason": "x", "scope": "zone"},
        {"kind": "retract", "target": "C-x", "reason": "x"},
        {"kind": "approve", "target": "C-x", "reason_code": "wrong"},
        {"kind": "expect", "target": "C-x", "reason": "x", "scope": "campus", "review_at": "2027-01-01"},
    ],
)
def test_the_command_model_refuses_what_the_contract_refuses(data: dict[str, Any]) -> None:
    command = {"id": "cmd-1", "role": "facility-manager", "at": AT} | data
    assert not COMMAND_SCHEMA.is_valid(command)
    with pytest.raises(CommandError):
        parse(command)


def test_each_kind_has_its_shared_statement_and_the_contract_kinds(catalog: Catalog) -> None:
    schema = json.loads((REPO / "queries" / "contract" / "command.schema.json").read_text(encoding="utf-8"))
    kinds = {k for branch in schema["oneOf"] for k in branch["properties"]["kind"]["enum"]}
    assert kinds == set(Command.model_fields["kind"].annotation.__args__)  # type: ignore[union-attr]
    for kind in kinds:
        assert statement_for(catalog, kind).path.parent.name == "commands"
    assert set(REASON_CODES) == set(schema["oneOf"][1]["properties"]["reason_code"]["enum"])


# --- Applying ----------------------------------------------------------------------------------------


def test_an_approval_writes_a_decision_and_one_ledger_event_once(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _cards(campus, catalog)[0]
    command = _command("approve", card["id"], reason="Seen on site.")
    applied = apply(campus, catalog, command)
    assert applied.row["decision"] == "D-cmd-approve-1" and applied.row["state"] == "approved"
    assert (applied.event.kind, applied.event.subject) == ("decided", "D-cmd-approve-1")
    assert json.loads(applied.event.payload_json) == command.payload()
    size, chain = _size(campus), events(campus)
    again = apply(campus, catalog, command)
    assert again.row == applied.row and again.event == applied.event
    assert _size(campus) == size and events(campus) == chain, "a command applies once"
    assert verify(campus).ok


def test_a_refused_command_writes_nothing_and_says_why(campus: relate.Connection, catalog: Catalog) -> None:
    card = _cards(campus, catalog)[0]
    size, chain = _size(campus), events(campus)
    with pytest.raises(CommandRefusedError, match="only an approved card can be withdrawn"):
        apply(campus, catalog, _command("withdraw", card["id"], reason="x"))
    with pytest.raises(CommandRefusedError, match="no card"):
        apply(campus, catalog, _command("approve", "C-none"))
    with pytest.raises(CommandRefusedError, match="no note"):
        apply(campus, catalog, _command("retract", "F-none", reason="x"))
    assert _size(campus) == size and events(campus) == chain


def test_expected_use_hands_back_a_prefilled_expect_command_with_a_scope(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = next(c for c in _cards(campus, catalog) if c["where"]["zone"] and c["finding"]["rule"])
    dismissal = _command("dismiss", card["id"], reason_code="expected_use", reason="Exam week.")
    applied = apply(campus, catalog, dismissal)
    assert _state(campus, card["id"]) == "dismissed"
    note = applied.follow_up
    assert note is not None and note == expect_from(campus, dismissal)
    assert COMMAND_SCHEMA.is_valid(note.payload())
    assert (note.kind, note.target, note.role, note.reason) == (
        "expect",
        card["id"],
        "facility-manager",
        "Exam week.",
    )
    assert (note.scope, note.rule_ids) == ("zone", [card["finding"]["rule"]])
    assert note.review_at == (dt.date(2026, 12, 3) + dt.timedelta(days=REVIEW_DAYS)).isoformat()
    written = apply(campus, catalog, note)
    assert written.row["about"] == card["where"]["zone"] and written.event.kind == "feedback_added"
    with pytest.raises(CommandRefusedError, match="already applied with other content"):
        apply(campus, catalog, _command("dismiss", card["id"], reason_code="wrong"))
    other = next(c for c in _cards(campus, catalog) if c["state"] == "new")
    assert (
        apply(campus, catalog, _command("dismiss", other["id"], n=2, reason_code="wrong")).follow_up is None
    )


def test_confirm_and_retract_are_applied_and_retract_is_recorded(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card, start = next(c for c in _cards(campus, catalog) if c["where"]["building"]), len(events(campus))
    confirm = _command(
        "confirm", card["id"], reason="A real fault.", scope="building", review_at="2027-01-15"
    )
    added = apply(campus, catalog, confirm)
    assert added.row == {
        "feedback": "F-cmd-confirm-1",
        "card": card["id"],
        "about": card["where"]["building"],
    }
    kind = campus.execute("MATCH (f:Feedback {id: 'F-cmd-confirm-1'}) RETURN f.kind AS k").fetchall()
    assert kind[0]["k"] == "confirm"
    retract = _command("retract", "F-cmd-confirm-1", reason="Fixed upstream.")
    closed = apply(campus, catalog, retract)
    assert (closed.event.kind, closed.event.subject) == ("feedback_retracted", "F-cmd-confirm-1")
    row = campus.execute(
        "MATCH (f:Feedback {id: 'F-cmd-confirm-1'}) RETURN f.closed_reason AS r, f.closed_by AS by"
    ).fetchall()
    assert dict(row[0]) == {"r": "retracted", "by": "cmd-retract-1"}, "closed, not deleted"
    added = [e.kind for e in events(campus)[start:] if e.kind != "genesis"]
    assert added == ["feedback_added", "feedback_retracted"]
    with pytest.raises(CommandRefusedError, match="already closed"):
        apply(campus, catalog, _command("retract", "F-cmd-confirm-1", n=2, reason="again"))


def test_a_judgment_id_names_the_card_it_explains(campus: relate.Connection, catalog: Catalog) -> None:
    explained = [c for c in _cards(campus, catalog) if c["judgment"]]
    counts: dict[str, int] = {}
    for card in explained:
        counts[str(card["judgment"])] = counts.get(str(card["judgment"]), 0) + 1
    single = next(c for c in explained if counts[str(c["judgment"])] == 1)
    assert card_for(campus, str(single["judgment"])) == single["id"]
    assert card_for(campus, "C-anything") == "C-anything"
    with pytest.raises(CommandError, match="no card"):
        card_for(campus, "J-000000000000")


def test_the_effect_lines_come_from_the_command_and_its_work_order(
    campus: relate.Connection, catalog: Catalog
) -> None:
    cards = _cards(campus, catalog)
    for card in cards:
        assert approval_effect(campus, _command("approve", card["id"])) == card["effect_text"]
    card = next(c for c in cards if c["work_order"].startswith("WO-"))
    assert card["effect_text"].startswith(f"If you approve, work order {card['work_order']} opens and Barid ")
    new = _command("approve", card["id"], work_order="WO-site-visit", action="Reset the AHU-1 schedule.")
    assert approval_effect(campus, new).startswith(
        "If you approve, work order WO-site-visit opens and Barid starts"
    )
    open_one = campus.execute(
        "MATCH (w:Intervention) WHERE w.status = 'approved' RETURN w.id AS id ORDER BY id LIMIT 1"
    ).fetchall()[0]["id"]
    joined = approval_effect(campus, _command("approve", card["id"], work_order=open_one))
    assert joined.startswith(f"If you approve, this card joins open work order {open_one}; ")
    assert "\n" not in joined and len(joined.split()) <= 20
    with pytest.raises(CommandError, match="effect lines"):
        approval_effect(campus, _command("dismiss", card["id"], reason_code="wrong"))


# --- Preview, diff and undo --------------------------------------------------------------------------


def test_a_preview_says_what_will_change_and_leaves_the_store_as_it_was(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _cards(campus, catalog)[0]
    size, chain, last = _size(campus), events(campus), head(campus)
    seq = 1 if last is None else last.seq + 1
    appended = {f"E-QA-DOH-{seq}"} | ({"E-QA-DOH-0"} if last is None else set())
    command = _command("approve", card["id"])
    shown = preview(campus, catalog, command)
    assert shown.refused is None
    assert shown.lines[0].startswith(f"{card['id']} ({card['title']}) moves from new to approved")
    assert shown.lines[1] == card["effect_text"]
    assert shown.lines[-1] == f"The ledger appends decided D-cmd-approve-1 as E-QA-DOH-{seq}."
    changes = {c.entity: c for c in shown.changes}
    assert changes["D-cmd-approve-1"].added and "DECIDES " + card["id"] in changes["D-cmd-approve-1"].links
    assert changes[card["id"]].properties["state"] == ("new", "approved")
    assert appended <= set(changes)
    assert "\n".join(changes[card["id"]].lines()).startswith(f"~ InboxItem {card['id']}\n")
    assert _size(campus) == size and events(campus) == chain, "the dry run is rolled back"
    assert diff(campus, catalog, command) == shown.changes
    refused = preview(campus, catalog, _command("withdraw", card["id"], reason="x"))
    assert refused.refused is not None and refused.changes == [] and refused.lines == [refused.refused]


def test_undo_withdraws_an_approval_and_retracts_a_note(campus: relate.Connection, catalog: Catalog) -> None:
    card = _cards(campus, catalog)[0]
    approval = _command("approve", card["id"])
    apply(campus, catalog, approval)
    back = undo(approval, role="engineer", at="2026-12-03T10:00:00+03:00", reason="Wrong unit.")
    assert (back.kind, back.target, back.id) == ("withdraw", card["id"], "cmd-approve-1-undo")
    shown = preview(campus, catalog, back)
    assert "approval D-cmd-approve-1 is superseded and kept" in shown.text()
    apply(campus, catalog, back)
    assert _state(campus, card["id"]) == "new", "a withdrawn approval needs a decision again"
    kept = campus.execute(
        "MATCH (w:Decision {id: 'D-cmd-approve-1-undo'})-[:SUPERSEDES]->(a:Decision {id: 'D-cmd-approve-1'}) "
        "RETURN count(a) AS n"
    ).fetchall()
    assert kept[0]["n"] == 1, "the approval stays, superseded"

    note = _command(
        "note",
        card["id"],
        reason="Contractor on site.",
        scope="building",
        valid_to="2026-12-10T00:00:00+03:00",
    )
    apply(campus, catalog, note)
    retract = undo(note, role="facility-manager", at="2026-12-04T09:00:00+03:00", reason="Left early.")
    assert (retract.kind, retract.target) == ("retract", "F-cmd-note-1")
    assert apply(campus, catalog, retract).event.kind == "feedback_retracted"
    for final in (_command("dismiss", card["id"], reason_code="wrong"), back, retract):
        with pytest.raises(CommandError, match="final"):
            undo(final, role="engineer", at=AT, reason="x")
    assert verify(campus).ok


_CHAIN = (
    "MATCH (x:Decision)-[:DECIDES]->(:InboxItem {id: $c}) "
    "OPTIONAL MATCH (x)-[:SUPERSEDES]->(p:Decision) RETURN x.id AS d, p.id AS p, x.at AS at ORDER BY at, d"
)


def test_a_withdrawn_approval_is_decided_again_with_one_decision_in_force(
    campus: relate.Connection, catalog: Catalog
) -> None:
    card = _cards(campus, catalog)[0]["id"]
    first = _command("approve", card)
    back = undo(first, role="engineer", at="2026-12-03T10:00:00+03:00", reason="Wrong unit.")
    again = _command("approve", card, n=2, at="2026-12-03T10:30:00+03:00")
    for command in (first, back, again):
        apply(campus, catalog, command)
    assert _state(campus, card) == "approved"
    chain = [(str(r["d"]), r["p"]) for r in campus.execute(_CHAIN, {"c": card}).fetchall()]
    assert chain == [
        ("D-cmd-approve-1", None),
        ("D-cmd-approve-1-undo", "D-cmd-approve-1"),
        ("D-cmd-approve-2", "D-cmd-approve-1-undo"),
    ], "each decision supersedes the one before it"
    shown = [c for c in _cards(campus, catalog) if c["id"] == card]
    decision = shown[0]["decision"] if len(shown) == 1 else None
    assert decision is not None and decision["id"] == "D-cmd-approve-2", "one row, its approval in force"

    # A replay of the older commands changes nothing: the card stays approved by the newest.
    size, ledger = _size(campus), events(campus)
    for command in (first, back):
        apply(campus, catalog, command)
    assert _state(campus, card) == "approved" and _size(campus) == size and events(campus) == ledger

    # Undone again, a dismissal now closes it, superseding the second withdrawal.
    second = undo(again, role="engineer", at="2026-12-03T11:00:00+03:00", reason="Still wrong.")
    apply(campus, catalog, second)
    dismissal = _command("dismiss", card, n=3, reason_code="wrong", at="2026-12-03T11:30:00+03:00")
    apply(campus, catalog, dismissal)
    assert _state(campus, card) == "dismissed"
    last = campus.execute(_CHAIN, {"c": card}).fetchall()[-1]
    assert (last["d"], last["p"]) == ("D-cmd-dismiss-3", "D-cmd-approve-2-undo")
    assert verify(campus).ok
    for check in catalog.of_kind("checks"):
        assert not campus.execute(check.statement).fetchall(), check.id


_GROUPED = "MATCH (c:InboxItem) WHERE EXISTS { (c)-[:COVERS]->() } RETURN c.id AS id ORDER BY c.rank LIMIT 10"
_COVERED = "MATCH (:InboxItem)-[r:COVERS]->() RETURN count(r) AS n"


def test_a_card_for_several_symptoms_is_approved_undone_and_dismissed(
    campus: relate.Connection, catalog: Catalog
) -> None:
    grouped = [str(r["id"]) for r in campus.execute(_GROUPED).fetchall()]
    assert len(grouped) >= 2, "the campus inbox groups the symptoms of one cause"
    cards = {c["id"]: c for c in _cards(campus, catalog)}
    one, two = cards[grouped[0]], cards[grouped[1]]
    assert len(one.get("symptoms", [])) > 1 or one["where"]["unit"], "a cause card lists its symptoms"
    covered = campus.execute(_COVERED).fetchall()[0]["n"]

    approval = _command("approve", one["id"], n=7)
    shown = preview(campus, catalog, approval)
    assert shown.refused is None and shown.lines[1] == one["effect_text"]
    assert apply(campus, catalog, approval).event.kind == "decided"
    assert _state(campus, one["id"]) == "approved"
    back = undo(approval, role="engineer", at="2026-12-03T10:00:00+03:00", reason="Wrong cause.")
    assert "is superseded and kept" in preview(campus, catalog, back).text()
    apply(campus, catalog, back)
    assert _state(campus, one["id"]) == "new"

    dismissal = _command("dismiss", two["id"], n=7, reason_code="wrong")
    assert preview(campus, catalog, dismissal).lines[0].endswith("moves from new to dismissed: wrong.")
    apply(campus, catalog, dismissal)
    assert _state(campus, two["id"]) == "dismissed"
    kept = campus.execute(_COVERED).fetchall()[0]["n"]
    assert kept == covered, "a decision keeps every symptom on its card"
    assert verify(campus).ok


# --- One writer --------------------------------------------------------------------------------------

_WRITES_DECISION = re.compile(r"\b(MERGE|CREATE)\s*\(\s*\w*\s*:\s*`?(Decision|\{Label\.DECISION\})\b")


def test_nothing_but_the_commands_module_writes_a_decision(catalog: Catalog) -> None:
    """A Decision is written only by queries/commands statements, which only agent/commands.py runs."""
    writers = {q.id for q in catalog.of_kind("commands") if _WRITES_DECISION.search(q.statement)}
    assert writers == {f"command_{kind}" for kind in DECISION_KINDS}
    statements = [
        p for p in (REPO / "queries").rglob("*.cypher") if _WRITES_DECISION.search(p.read_text("utf-8"))
    ]
    assert {p.parent.name for p in statements} == {"commands"}
    runners = (*writers, 'of_kind("commands")', "Label.DECISION", ":Decision")
    modules = {
        path.relative_to(REPO / "src").as_posix()
        for path in (REPO / "src").rglob("*.py")
        if "schema" not in path.parts and any(name in path.read_text("utf-8") for name in runners)
    }
    # commands.py applies the statements and audit.py reads decisions. export/bundle.py only copies the
    # statements' text into the browser bundle: the browser applies them to a person's own copy.
    # rehearsal.py reads decisions to check that the follow-ups landed in its store copies, and empties
    # those copies (clones of the committed stores) before building them, as a fresh build starts.
    # pack.py copies decisions into the audit pack and export/notebook.py writes them into the field
    # notebook: both only read them.
    assert modules == {
        "barid/agent/commands.py",
        "barid/agent/audit.py",
        "barid/export/bundle.py",
        "barid/agent/rehearsal.py",
        "barid/agent/pack.py",
        "barid/export/notebook.py",
    }
    for reader in ("agent/pack.py", "export/notebook.py"):
        assert not _WRITES_DECISION.search((REPO / "src" / "barid" / reader).read_text("utf-8")), reader
    rehearsal = (REPO / "src" / "barid" / "agent" / "rehearsal.py").read_text("utf-8")
    assert re.findall(r"\b(CREATE|MERGE|SET|DELETE)\b", rehearsal) == ["DELETE"]
    assert "DETACH DELETE" in rehearsal and "copy = clone(" in rehearsal, "it deletes only on its own copies"
    audit = (REPO / "src" / "barid" / "agent" / "audit.py").read_text("utf-8")
    clone = audit[audit.index("def clone_decisions(") :]
    assert "CREATE" not in audit.removesuffix(clone), "the audit module writes only through ledger_append"
    assert "relate.connect(str(store), read_only=True)" in clone, "and its clone copies a store it reads only"
