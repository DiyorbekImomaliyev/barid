"""The inbox contract, from the Python end.

The schemas in ``queries/contract`` validate the fixtures; the statements in ``queries/commands``
run on a copy of the campus store and leave the graph the design describes; ``agent_inbox``
returns the cards the fixture holds. The browser checks the same fixtures against the same
schemas (``web/src/data/contract.test.ts``), so the two ends agree through them.

The fixtures are generated from the store: ``BARID_UPDATE_FIXTURES=1 pytest tests/agent/test_contract.py``
rewrites them, and ``git diff`` shows what changed in the campus inbox.
"""

from __future__ import annotations

import json
import os
import shutil
import statistics
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_type_hints

import pytest
import relate
from jsonschema import Draft202012Validator
from rich.console import Console

from barid.agent.commands import apply, parse
from barid.agent.digest import canonical, digest
from barid.agent.horizon import store_instant
from barid.agent.inbox import (
    CARD_STATES,
    CardDecision,
    CardEvidence,
    CardFinding,
    CardFlags,
    CardValue,
    CardWhere,
    InboxCard,
    build_cards,
    read_cards,
)
from barid.agent.render import card_text, render_inbox, render_replay, value_line
from barid.agent.replay import CallCheck, ReplayResult
from barid.agent.session import load_session
from barid.catalog import Catalog
from barid.mv.impact import ImpactFactors

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / "queries" / "contract"
FIXTURES = Path(__file__).parent / "fixtures"
CAMPUS = REPO / "stores" / "qa-doh-campus.rl"
UPDATE = os.environ.get("BARID_UPDATE_FIXTURES") == "1"
GENESIS = "sha256:" + "0" * 64
PARAM_TYPES = ("STRING", "INTEGER", "FLOAT", "BOOLEAN", "LIST<STRING>")


def _schema(name: str) -> dict[str, Any]:
    return json.loads((CONTRACT / f"{name}.schema.json").read_text(encoding="utf-8"))


SCHEMAS = {name: _schema(name) for name in ("inbox_card", "command", "decision", "ledger_event")}
VALIDATORS = {name: Draft202012Validator(schema) for name, schema in SCHEMAS.items()}


def _valid(name: str, value: object) -> None:
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in VALIDATORS[name].iter_errors(value)]
    assert not errors, f"{name}: {errors[:5]}"


def _json(value: object) -> Any:
    """``value`` as JSON reads it back: what a fixture holds."""
    return json.loads(json.dumps(value))


def _fixture(name: str, value: object) -> Any:
    path = FIXTURES / name
    if UPDATE:
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


# --- The schemas ------------------------------------------------------------------------------------

ADDED_KEYS = frozenset({"place", "rule_title", "symptoms", "work_order_shown"})
"""Keys added after version 1 of the card: every card carries them, a version-1 reader need not."""
GROUP_KEYS = frozenset({"rooms", "rooms_open", "floors", "room_names", "shared"})
"""Keys only a card that groups guest rooms carries (a hotel's card is one per cause)."""


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_each_schema_is_a_valid_draft_2020_12_schema(name: str) -> None:
    Draft202012Validator.check_schema(SCHEMAS[name])


def test_the_card_embeds_the_decision_record() -> None:
    card = SCHEMAS["inbox_card"]["properties"]["decision"]
    record = SCHEMAS["decision"]
    assert card["type"] == ["object", "null"] and record["type"] == "object"
    assert card["required"] == record["required"]
    strip = {"description"}
    assert {k: {a: b for a, b in v.items() if a not in strip} for k, v in card["properties"].items()} == {
        k: {a: b for a, b in v.items() if a not in strip} for k, v in record["properties"].items()
    }


@pytest.mark.parametrize(
    ("hints", "schema"),
    [
        (InboxCard, ()),
        (CardFinding, ("finding",)),
        (CardWhere, ("where",)),
        (CardValue, ("value",)),
        (CardDecision, ("decision",)),
        (CardFlags, ("flags",)),
        (CardEvidence, ("evidence", "items")),
    ],
)
def test_the_python_card_types_name_the_schema_keys(hints: type, schema: tuple[str, ...]) -> None:
    node = SCHEMAS["inbox_card"]
    for key in schema:
        node = node["properties"][key] if key != "items" else node["items"]
    assert list(get_type_hints(hints)) == list(node["properties"])
    assert sorted(node["required"]) == sorted(set(node["properties"]) - ADDED_KEYS - GROUP_KEYS)


def test_the_card_states_are_the_schema_states() -> None:
    assert list(CARD_STATES) == SCHEMAS["inbox_card"]["properties"]["state"]["enum"]


# --- The statements ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(REPO / "queries")


def _command_kinds() -> dict[str, dict[str, Any]]:
    """Command kind -> the schema branch that shapes it."""
    return {
        kind: branch
        for branch in SCHEMAS["command"]["oneOf"]
        for kind in branch["properties"]["kind"]["enum"]
    }


def test_each_command_kind_has_exactly_one_statement(catalog: Catalog) -> None:
    applied = [str(kind) for q in catalog.of_kind("commands") for kind in q.meta.get("commands", [])]
    assert sorted(applied) == sorted(_command_kinds())


def test_a_command_binds_to_its_statement_by_its_own_keys(catalog: Catalog) -> None:
    """Every statement parameter is a key of each command it applies, so a command is its parameters."""
    for query in catalog.of_kind("commands"):
        for kind in query.meta.get("commands", []):
            keys = set(_command_kinds()[kind]["properties"])
            assert set(query.params) <= keys, f"{query.id} ({kind}): {sorted(set(query.params) - keys)}"
            assert set(_command_kinds()[kind]["required"]) <= set(query.params) | {"kind"}


def test_every_write_parameter_is_typed(catalog: Catalog) -> None:
    untyped = [
        f"{q.id}.{name}"
        for q in catalog.of_kind("commands")
        for name, text in q.params.items()
        if not text.startswith(PARAM_TYPES)
    ]
    assert not untyped


def test_ledger_append_binds_a_ledger_event(catalog: Catalog) -> None:
    assert set(catalog.get("ledger_append").params) == set(SCHEMAS["ledger_event"]["properties"])


# --- The campus inbox -------------------------------------------------------------------------------


def _copy(tmp: Path) -> relate.Connection:
    if not CAMPUS.exists():
        pytest.skip("campus store not built")
    target = tmp / "campus.rl"
    shutil.copyfile(CAMPUS, target)
    return relate.connect(str(target))


@pytest.fixture(scope="module")
def inbox(tmp_path_factory: pytest.TempPathFactory, catalog: Catalog) -> Iterator[relate.Connection]:
    """A copy of the campus store with its cards built as the build does, at the store's own instant
    (memory's verdict then is the shipped one whatever the day); never written to after that."""
    db = _copy(tmp_path_factory.mktemp("inbox"))
    build_cards(db, catalog, at=store_instant(db, catalog))
    yield db
    db.close()


@pytest.fixture
def fresh(tmp_path: Path, catalog: Catalog) -> Iterator[relate.Connection]:
    """A copy with its cards built, for a test that writes."""
    db = _copy(tmp_path)
    # the store ships its build-time ledger; these tests write a chain of their own from the genesis,
    # so the people's notes and decisions that chain recorded go with it
    db.execute("MATCH (n) WHERE n:LedgerEvent OR n:Feedback OR n:Decision DETACH DELETE n").consume()
    build_cards(db, catalog, at=store_instant(db, catalog))  # the store's instant: the same on every run
    yield db
    db.close()


def test_the_catalogue_read_returns_the_fixture_cards(inbox: relate.Connection, catalog: Catalog) -> None:
    cards = _json(read_cards(inbox, catalog))
    for card in cards:
        _valid("inbox_card", card)
    assert cards, "the campus store should card its judged findings"
    assert cards == _fixture("inbox_campus.json", _session(inbox, catalog, cards))["cards"]


def test_cards_are_ranked_and_honest(inbox: relate.Connection, catalog: Catalog) -> None:
    cards = read_cards(inbox, catalog)
    assert [c["rank"] for c in cards] == list(range(1, len(cards) + 1))
    still_open = [c["finding"]["status"] == "open" for c in cards]
    assert still_open == sorted(still_open, reverse=True), "open findings come before ended ones"
    ended = [c["finding"]["last_seen"] for c in cards if c["finding"]["status"] != "open"]
    assert ended == sorted(ended, reverse=True), "ended findings go newest first"
    for card in cards:
        value = card["value"]
        # Measured only where a person's approval authorised a work order M&V verified (the I1 cards).
        assert (value["basis"] == "measured") == (card["state"] == "verified"), card["id"]
        assert (value["kwh"] is None) == (value["basis"] == "none")
        assert value["basis"] != "estimate" or value["kwh"] > 0, "an estimate is never zero"
        assert value["basis"] != "none" or value["note"], "none always says why"
        assert value["simulated"], "the campus is simulated, and every card must say so"
        assert "\n" not in card["effect_text"] and len(card["effect_text"].split()) <= 20
        assert (card["text_source"] == "model") == (card["judgment"] is not None)
        assert card["evidence"] and card["evidence"][0]["fact"] == "finding"


def test_every_chip_opens_a_catalogue_read_with_rows(inbox: relate.Connection, catalog: Catalog) -> None:
    for card in read_cards(inbox, catalog):
        for chip in card["evidence"]:
            query = catalog.get(chip["query"])
            assert query.kind == "catalog" and set(chip["params"]) == set(query.params), chip
            assert inbox.execute(query.statement, chip["params"]).fetchall(), chip


def test_building_twice_writes_the_same_inbox(fresh: relate.Connection, catalog: Catalog) -> None:
    before = _json(read_cards(fresh, catalog))
    nodes = fresh.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"]
    build_cards(fresh, catalog)
    assert _json(read_cards(fresh, catalog)) == before
    assert fresh.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"] == nodes


def test_the_read_filters_by_building(inbox: relate.Connection, catalog: Catalog) -> None:
    cards = read_cards(inbox, catalog)
    building = cards[0]["where"]["building"]
    some = read_cards(inbox, catalog, building=building)
    assert some and all(c["where"]["building"] == building for c in some)
    assert len(some) < len(cards)


def test_agent_inbox_stays_inside_the_catalogue_budget(inbox: relate.Connection, catalog: Catalog) -> None:
    statement = catalog.get("agent_inbox").statement
    times: list[float] = []
    for _ in range(22):
        started = time.perf_counter()
        inbox.execute(statement, {"building": None, "limit": 500}).fetchall()
        times.append((time.perf_counter() - started) * 1000)
    assert statistics.median(times[2:]) <= 100.0


# --- Commands ---------------------------------------------------------------------------------------


def _session(db: relate.Connection, catalog: Catalog, cards: list[dict[str, Any]]) -> dict[str, Any]:
    """The scripted commands for these cards, applied to a scratch copy: what the fixture records.

    Cards are picked by what they carry, not by id, so the script follows the store: one with a
    judgment's proposal, one with a code work order, then the next two in rank order.
    """
    proposed = next(c for c in cards if c["work_order"].startswith("INT-"))
    opened = next(c for c in cards if c["work_order"].startswith("WO-") and c["where"]["unit"])
    rest = [c for c in cards if c["id"] not in {proposed["id"], opened["id"]}]
    dismissed, noted = rest[0], rest[1]
    at = "2026-12-03T{}:00+03:00".format
    commands: list[dict[str, Any]] = [
        {
            "id": "cmd-0001",
            "kind": "approve",
            "target": proposed["id"],
            "role": "facility-manager",
            "at": at("09:00"),
        },
        {
            "id": "cmd-0002",
            "kind": "approve",
            "target": opened["id"],
            "role": "engineer",
            "at": at("09:05"),
            "reason": "Seen on site.",
        },
        {
            "id": "cmd-0003",
            "kind": "dismiss",
            "target": dismissed["id"],
            "role": "facility-manager",
            "at": at("09:10"),
            "reason_code": "expected_use",
            "reason": "Exam week: the hall was booked.",
        },
        {
            "id": "cmd-0004",
            "kind": "expect",
            "target": noted["id"],
            "role": "facility-manager",
            "at": at("09:15"),
            # Quotes, escapes, a control character and non-ASCII: what canonical JSON must agree on.
            "reason": 'Expected: "Iftar" events run late in Ramadan.\n\t'
            + "\u0628\u0627\u0631\u062f ✓ 22 °C 🌡\\ \u0001",
            "scope": "building",
            "review_at": "2027-03-01",
        },
        {
            "id": "cmd-0005",
            "kind": "withdraw",
            "target": opened["id"],
            "role": "engineer",
            "at": at("09:20"),
            "reason": "Wrong unit — the fault is upstream.",
        },
        {
            "id": "cmd-0006",
            "kind": "retract",
            "target": "F-cmd-0004",
            "role": "facility-manager",
            "at": at("09:25"),
            "reason": "Ramadan is over.",
        },
    ]
    return {"cards": cards, "commands": commands}


def _apply(db: relate.Connection, catalog: Catalog, command: dict[str, Any]) -> list[dict[str, Any]]:
    """Bind a command to its statement by its own keys (absent keys are null) and run it."""
    query = next(q for q in catalog.of_kind("commands") if command["kind"] in q.meta.get("commands", []))
    params = {name: command.get(name) for name in query.params}
    return [dict(r) for r in db.execute(query.statement, params).fetchall()]


_DECISIONS = """
MATCH (d:Decision)-[:DECIDES]->(c:InboxItem)
OPTIONAL MATCH (d)-[:SUPERSEDES]->(p:Decision)
RETURN {id: d.id, kind: d.kind, role: d.role, at: toString(d.at), command_id: d.command_id, card: c.id,
        reason: d.reason, reason_code: d.reason_code, work_order: d.work_order, supersedes: p.id} AS d
ORDER BY d.id
"""


def _decisions(db: relate.Connection) -> list[dict[str, Any]]:
    return [dict(r["d"]) for r in db.execute(_DECISIONS).fetchall()]


def _graph(db: relate.Connection) -> tuple[int, int]:
    nodes = db.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"]
    rels = db.execute("MATCH ()-[r]->() RETURN count(r) AS n").fetchall()[0]["n"]
    return int(nodes), int(rels)


def test_the_scripted_commands_leave_the_designed_graph(fresh: relate.Connection, catalog: Catalog) -> None:
    fixture = json.loads((FIXTURES / "inbox_campus.json").read_text(encoding="utf-8"))
    for command in fixture["commands"]:
        _valid("command", command)
        # The statement, then the command's ledger event, which links a note to the event that wrote it.
        assert apply(fresh, catalog, parse(command)).row, command["id"]
    touched = {c["target"] for c in fixture["commands"] if c["target"].startswith("C-")}
    after = [c for c in _json(read_cards(fresh, catalog)) if c["id"] in touched]
    decisions = _json(_decisions(fresh))
    for card in after:
        _valid("inbox_card", card)
    for decision in decisions:
        _valid("decision", decision)

    states = {c["id"]: c["state"] for c in after}
    by_id = {c["id"]: c for c in fixture["commands"]}
    assert states[by_id["cmd-0001"]["target"]] == "approved"
    assert states[by_id["cmd-0003"]["target"]] == "dismissed"
    assert states[by_id["cmd-0005"]["target"]] == "new", "a withdrawn approval needs a decision again"
    assert states[by_id["cmd-0004"]["target"]] == "new", "a note does not decide a card"
    kinds = {d["id"]: (d["kind"], d["supersedes"]) for d in decisions}
    assert kinds["D-cmd-0002"] == ("approve", None), "a superseded approval is kept"
    assert kinds["D-cmd-0005"] == ("withdraw", "D-cmd-0002")
    proposal = fresh.execute(
        "MATCH (:Decision {id: 'D-cmd-0001'})-[:AUTHORISES]->(w:Intervention) "
        "RETURN w.status AS s, w.plan_frozen_at IS NOT NULL AS frozen"
    ).fetchall()
    assert [dict(r) for r in proposal] == [{"s": "approved", "frozen": True}]
    note = fresh.execute(
        "MATCH (f:Feedback {id: 'F-cmd-0004'})-[:ABOUT]->(x:Building) "
        "RETURN f.kind AS kind, f.closed_reason AS closed, f.text AS text, x.id AS about"
    ).fetchall()
    assert [dict(r) for r in note] == [
        {
            "kind": "expected",
            "closed": "retracted",
            "text": by_id["cmd-0004"]["reason"],
            "about": next(c for c in after if c["id"] == by_id["cmd-0004"]["target"])["where"]["building"],
        }
    ]
    session = _fixture("inbox_campus.json", {**fixture, "decisions": decisions, "cards_after": after})
    assert decisions == session["decisions"] and after == session["cards_after"]

    graph = _graph(fresh)
    for command in fixture["commands"]:
        assert len(_apply(fresh, catalog, command)) == 1, f"replaying {command['id']}"
    assert _graph(fresh) == graph and _json(_decisions(fresh)) == decisions, "a command applies once"
    for check in catalog.of_kind("checks"):
        assert not fresh.execute(check.statement).fetchall(), check.id


def _refused(db: relate.Connection, catalog: Catalog, command: dict[str, Any]) -> bool:
    return _apply(db, catalog, command) == []


def test_a_command_the_state_does_not_allow_is_refused(fresh: relate.Connection, catalog: Catalog) -> None:
    cards = read_cards(fresh, catalog)
    one, two = cards[0]["id"], cards[1]["id"]
    base = {"role": "facility-manager", "at": "2026-12-03T10:00:00+03:00"}
    assert _refused(
        fresh, catalog, {**base, "id": "r-1", "kind": "dismiss", "target": one, "reason_code": "bored"}
    )
    assert _refused(fresh, catalog, {**base, "id": "r-2", "kind": "withdraw", "target": one, "reason": "x"})
    assert not _refused(
        fresh, catalog, {**base, "id": "r-3", "kind": "dismiss", "target": one, "reason_code": "wrong"}
    )
    assert _refused(fresh, catalog, {**base, "id": "r-4", "kind": "approve", "target": one})
    assert _refused(fresh, catalog, {**base, "id": "r-3", "kind": "approve", "target": two}), (
        "an id names one decision"
    )
    zone_less = next(c for c in cards if c["where"]["zone"] is None)
    note = {**base, "id": "r-5", "kind": "note", "target": zone_less["id"], "reason": "x", "scope": "zone"}
    assert _refused(fresh, catalog, {**note, "review_at": "2027-01-01"}), "no zone to be about"
    assert _refused(fresh, catalog, {**note, "scope": "building"}), "a note needs an end or a review date"
    assert _refused(
        fresh, catalog, {**base, "id": "r-6", "kind": "retract", "target": "F-none", "reason": "x"}
    )


def test_only_a_verified_outcome_makes_a_card_measured(fresh: relate.Connection, catalog: Catalog) -> None:
    card = next(c for c in read_cards(fresh, catalog) if c["work_order"].startswith("WO-"))
    command = {
        "id": "v-1",
        "kind": "approve",
        "target": card["id"],
        "role": "engineer",
        "at": "2026-12-03T09:00:00+03:00",
    }
    _apply(fresh, catalog, command)
    verify = catalog.get("card_verify").statement
    params = {"card": card["id"], "at": "2027-06-01T09:00:00+03:00"}
    # A test outcome on the scratch copy only, shaped like barid.mv's: thermal kWh with the
    # electricity restatement beside it.
    fresh.execute(
        "MATCH (w:Intervention {id: $w}) "
        "CREATE (w)-[:VERIFIED_BY]->(:Outcome:Addressable {id: 'test-outcome', verdict: 'inconclusive', "
        "saved_kwh: 1000.0, saved_kwh_elec: 256.0, ci_low: 500.0, ci_high: 1500.0, tariff_qar_per_kwh: 0.13, "
        "saved_tco2: 0.12, reporting_start: '2027-01-01', reporting_end: '2027-05-31', simulated: true})",
        {"w": card["work_order"]},
    ).consume()
    assert fresh.execute(verify, params).fetchall() == []
    value = next(c for c in read_cards(fresh, catalog) if c["id"] == card["id"])["value"]
    assert (value["basis"], value["verdict"]) == (card["value"]["basis"], "inconclusive")

    fresh.execute("MATCH (o:Outcome {id: 'test-outcome'}) SET o.verdict = 'verified'").consume()
    assert [dict(r)["state"] for r in fresh.execute(verify, params).fetchall()] == ["verified"]
    assert len(fresh.execute(verify, params).fetchall()) == 1, "verifying again changes nothing"
    after = _json(next(c for c in read_cards(fresh, catalog) if c["id"] == card["id"]))
    _valid("inbox_card", after)
    assert after["state"] == "verified"
    assert after["value"] | {"period": None} == {
        "what": "saving",
        "basis": "measured",
        "kwh": 256.0,
        "low": 128.0,
        "high": 384.0,
        "qar": 33.0,
        "tco2": 0.12,
        "period": None,
        "simulated": True,
        "source": "test-outcome",
        "verdict": "verified",
        "note": None,
    }
    assert after["evidence"][-1] == {
        "fact": "value",
        "query": "agent_outcome_lookup",
        "params": {"ids": [card["work_order"]]},
    }


def test_an_anomaly_gets_a_card_with_its_excess_in_electricity(
    fresh: relate.Connection, catalog: Catalog
) -> None:
    # A test anomaly on the scratch copy only, shaped like the residual detector's.
    fresh.execute(
        "MATCH (m:Meter {id: 'LH-M-CHW'}) "
        "CREATE (:Anomaly:Finding:Addressable {id: 'A-LH-M-CHW-2026-10-12', day: date('2026-10-12'), "
        "residual_kwh: 3516.85284, status: 'open', band_lo: 9000.0, band_hi: 11000.0})-[:ON_METER]->(m)"
    ).consume()
    build_cards(fresh, catalog)
    card = _json(next(c for c in read_cards(fresh, catalog) if c["finding"]["kind"] == "anomaly"))
    _valid("inbox_card", card)
    assert card["id"] == "C-A-LH-M-CHW-2026-10-12" and card["text_source"] == "fallback"
    assert card["title"] == "Lecture Hall used extra cooling on 12 Oct"
    assert card["where"] | {"zones": None} == {
        "place": "Lecture Hall",
        "site": "QA-DOH",
        "building": "QA-DOH-LH",
        "zone": None,
        "unit": None,
        "meter": "LH-M-CHW",
        "zones": None,
    }
    assert (card["value"]["what"], card["value"]["basis"], card["value"]["kwh"]) == (
        "excess",
        "estimate",
        900.0,
    )
    assert card["evidence"] == [
        {
            "fact": "value",
            "query": "agent_daily_energy",
            "params": {"building": "QA-DOH-LH", "since": "2026-10-12", "until": "2026-10-12", "limit": 1},
        }
    ]


# --- The ledger -------------------------------------------------------------------------------------


def _events(commands: list[dict[str, Any]], cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sample events over the scripted session: the genesis, a card, then each command."""
    first = cards[0]
    payloads: list[tuple[str, str, str, dict[str, Any]]] = [
        ("genesis", "QA-DOH", "2026-12-03T08:00:00+03:00", {"site": "QA-DOH", "schema_version": "2.0.0"}),
        (
            "card_created",
            first["id"],
            "2026-12-03T08:30:00+03:00",
            {
                "card": first["id"],
                "finding": first["finding"]["id"],
                "rank": 1,
                "text_source": first["text_source"],
            },
        ),
    ]
    for c in commands:
        if c["kind"] == "retract":
            payloads.append(("feedback_retracted", c["target"], c["at"], c))
        elif c["kind"] in {"approve", "dismiss", "withdraw"}:
            payloads.append(("decided", "D-" + c["id"], c["at"], c))
        else:
            payloads.append(("feedback_added", "F-" + c["id"], c["at"], c))
    events: list[dict[str, Any]] = []
    prev = GENESIS
    for seq, (kind, subject, at, payload) in enumerate(payloads):
        event = {
            "id": f"E-QA-DOH-{seq}",
            "seq": seq,
            "kind": kind,
            "subject": subject,
            "at": at,
            "payload_json": canonical(payload),
            "prev_hash": prev,
        }
        prev = digest(event)
        events.append({"payload": payload, "canonical": canonical(event), "event": {**event, "hash": prev}})
    return events


def _ints_and_ascii_keys(value: object) -> bool:
    if isinstance(value, float):
        return False
    if isinstance(value, dict):
        return all(k.isascii() and _ints_and_ascii_keys(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_ints_and_ascii_keys(v) for v in value)
    return True


def test_the_hash_parity_fixture_follows_the_hash_rule() -> None:
    session = json.loads((FIXTURES / "inbox_campus.json").read_text(encoding="utf-8"))
    parity = _fixture(
        "hash_parity.json",
        {
            "rule": SCHEMAS["ledger_event"]["description"],
            "genesis_prev_hash": GENESIS,
            "events": _events(session["commands"], session["cards"]),
        },
    )
    assert parity["events"] == _json(_events(session["commands"], session["cards"]))
    prev = GENESIS
    for entry in parity["events"]:
        event = entry["event"]
        _valid("ledger_event", event)
        body = {k: v for k, v in event.items() if k != "hash"}
        assert _ints_and_ascii_keys(entry["payload"]) and _ints_and_ascii_keys(body)
        assert event["payload_json"] == canonical(entry["payload"])
        assert entry["canonical"] == canonical(body)
        assert event["hash"] == digest(body) and event["prev_hash"] == prev
        prev = event["hash"]
    assert any(not ch.isascii() for e in parity["events"] for ch in e["canonical"]), "cover non-ASCII text"


def test_the_chain_appends_only_at_its_head(fresh: relate.Connection, catalog: Catalog) -> None:
    session = json.loads((FIXTURES / "inbox_campus.json").read_text(encoding="utf-8"))
    parity = json.loads((FIXTURES / "hash_parity.json").read_text(encoding="utf-8"))
    for command in session["commands"]:
        _apply(fresh, catalog, command)
    append = catalog.get("ledger_append").statement
    events = [e["event"] for e in parity["events"]]
    assert fresh.execute(append, events[2]).fetchall() == [], "no event before its predecessor"
    for event in events + events:
        assert [dict(r) for r in fresh.execute(append, event).fetchall()] == [
            {"event": event["id"], "hash": event["hash"]}
        ]
    fork = {**events[3], "payload_json": "{}", "hash": "sha256:" + "f" * 64}
    assert fresh.execute(append, fork).fetchall() == [], "a fork is refused"
    stored = fresh.execute(
        "MATCH (e:LedgerEvent) RETURN e {.id, .seq, .kind, .subject, .payload_json, .prev_hash, .hash, "
        "at: toString(e.at)} AS e ORDER BY e.seq"
    ).fetchall()
    assert [dict(r["e"]) for r in stored] == events, "the graph keeps the hashed text exactly"
    linked = fresh.execute("MATCH (e:LedgerEvent)-[:RECORDS]->(s) RETURN count(DISTINCT e) AS n").fetchall()
    assert linked[0]["n"] == len(events)
    shape = catalog.get("check_ledger_chain_shape").statement
    assert not fresh.execute(shape).fetchall()


# --- Rendering --------------------------------------------------------------------------------------


def test_a_card_leads_with_electricity_and_its_basis(inbox: relate.Connection, catalog: Catalog) -> None:
    cards = read_cards(inbox, catalog)
    sized = next(c for c in cards if c["value"]["kwh"])
    head, money = value_line(sized["value"])
    assert head.startswith(f"{sized['value']['kwh']:,.0f} kWh electricity saved")
    assert "estimate" in head and "simulated" in head and "measured" not in head
    assert money.startswith("about QAR")
    unsized = next(c for c in cards if c["value"]["basis"] == "none")
    assert value_line(unsized["value"]) == (f"No kWh value: {unsized['value']['note']}", "")
    text = card_text(sized)
    assert text.index("kWh electricity") < text.index("QAR") and sized["effect_text"] in text
    console = Console(record=True, width=200)
    render_inbox(console, cards[:3])
    shown = console.export_text()
    assert all(card["title"] in shown for card in cards[:3]) and "kWh electricity" in shown


def test_a_replay_lists_the_calls_whose_text_changed() -> None:
    record = load_session(REPO / "src" / "barid" / "agent" / "sessions" / "flagship.json")
    checks = [
        CallCheck(n=1, tool="query", ok=True, note="same rows"),
        CallCheck(n=4, tool="agent_faults", ok=True, note="same rows, text changed", text_changed=True),
    ]
    console = Console(record=True, width=200)
    render_replay(console, ReplayResult(record=record, checks=checks, diagnosis=record.diagnosis))
    assert "Statement text changed since recording, same rows: #4 agent_faults." in console.export_text()


def test_the_agent_cannot_reach_a_command(catalog: Catalog) -> None:
    """The guard serves only catalogue reads with an agent, fdd or mv id; commands are neither."""
    commands = catalog.of_kind("commands")
    assert commands and not any(q.id.startswith(("agent_", "fdd_", "mv_")) for q in commands)


@pytest.mark.parametrize("fixture", ["inbox_campus.json", "inbox_hotel.json"])
def test_a_cards_money_and_carbon_follow_its_kwh(fixture: str) -> None:
    """A card's small money figure is its electricity at the one illustrative tariff, and its carbon
    the same electricity at the grid's factor: summed over zones or carried to a year, neither
    drifts from the kWh printed beside it."""
    factors = ImpactFactors()
    values = [card["value"] for card in json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))["cards"]]
    priced = [v for v in values if v["kwh"] is not None and v["qar"] is not None]
    assert priced, "no card carries a money figure"
    for value in priced:
        assert abs(value["qar"] - value["kwh"] * factors.tariff_qar_per_kwh) <= 1.0, value
        assert abs(value["tco2"] - value["kwh"] * factors.grid_kgco2_per_kwh / 1000.0) <= 0.011, value
