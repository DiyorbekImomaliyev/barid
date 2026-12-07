"""CI invariants in queries/checks: silent on a well-formed store, loud on each defect they name."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import relate
from typer.testing import CliRunner

from barid.catalog import Catalog
from barid.cli import app
from barid.schema import stamp_labels
from barid.store import clone, open_store

REPO = Path(__file__).resolve().parents[1]
CHECKS = Catalog.load(REPO / "queries").of_kind("checks")
BY_ID = {check.id: check for check in CHECKS}

_AT = "datetime('2026-12-01T02:07:00[Asia/Qatar]')"
_LATER = "datetime('2026-12-02T08:00:00[Asia/Qatar]')"

WELL_FORMED = f"""
CREATE (site:Site {{id: 'S'}}), (b:Building {{id: 'B', use_type: 'hotel'}}), (fl:Floor {{id: 'F'}}),
       (z:Zone {{id: 'Z1'}}), (z2:Zone {{id: 'Z2'}}), (gr:GuestRoom:Room {{id: 'R101', number: '101'}}),
       (ch:Chiller {{id: 'CH-1'}}), (ets:ETS {{id: 'ETS-1'}}), (ahu:AHU {{id: 'AHU-1'}}),
       (vav:VAV {{id: 'VAV-1'}}), (fcu:FCU {{id: 'FCU-1'}}),
       (m:Meter {{id: 'M', kind: 'chilledwater', unit: 'kWh_th'}}),
       (rule:Rule {{id: 'H7', title: 'Humidity guard', safety_floor: true}}),
       (f:Fault:Finding {{id: 'F1', status: 'open'}}),
       (stay:RoomStay {{id: 'RS-R101-2026-12-01', status: 'rented', arrive: date('2026-12-01'),
                       depart: date('2026-12-03'), guests: 2}}),
       (next:RoomStay {{id: 'RS-R101-2026-12-03', status: 'rented', arrive: date('2026-12-03'),
                       depart: date('2026-12-04')}}),
       (card:InboxItem {{id: 'C-F1', state: 'new', opened_at: {_AT}, text_source: 'model', rank: 1}}),
       (j:Judgment {{id: 'J1', model: 'm', claim: 'c',
                    created_at: datetime('2026-12-07T09:00:00[Asia/Qatar]'),
                    recommended_action: 'Reset the AHU-1 schedule.'}}),
       (i:Intervention {{id: 'I1', action: 'reset', status: 'approved'}}),
       (o:Outcome {{id: 'I1-outcome', saved_kwh: 1.0, meter: 'M'}}),
       (approve:Decision {{id: 'D-cmd-1', kind: 'approve', role: 'engineer', at: {_AT},
                          command_id: 'cmd-1'}}),
       (withdraw:Decision {{id: 'D-cmd-2', kind: 'withdraw', role: 'engineer', at: {_LATER},
                           command_id: 'cmd-2'}}),
       (old:Feedback {{id: 'FB-1', kind: 'expected', text: 'Wedding setup', valid_from: {_AT},
                      recorded_at: {_AT}, by_role: 'operator', scope: 'zone',
                      review_at: date('2026-12-08'), closed_at: {_LATER}, closed_reason: 'superseded',
                      closed_by: 'cmd-4'}}),
       (new:Feedback {{id: 'FB-2', kind: 'expected', text: 'Wedding until Friday', valid_from: {_AT},
                      recorded_at: {_LATER}, by_role: 'operator', scope: 'zone',
                      valid_to: datetime('2026-12-04T23:00:00[Asia/Qatar]')}}),
       (e0:LedgerEvent {{id: 'E-S-0', seq: 0, kind: 'card_created', subject: 'C-F1', at: {_AT},
                        payload_json: '{{}}', prev_hash: '', hash: 'h0'}}),
       (e1:LedgerEvent {{id: 'E-S-1', seq: 1, kind: 'decided', subject: 'D-cmd-1', at: {_LATER},
                        payload_json: '{{}}', prev_hash: 'h0', hash: 'h1'}}),
       (e2:LedgerEvent {{id: 'E-S-2', seq: 2, kind: 'feedback_added', subject: 'FB-1', at: {_AT},
                        payload_json: '{{"id":"cmd-3"}}', prev_hash: 'h1', hash: 'h2'}}),
       (e3:LedgerEvent {{id: 'E-S-3', seq: 3, kind: 'feedback_added', subject: 'FB-2', at: {_LATER},
                        payload_json: '{{"id":"cmd-4"}}', prev_hash: 'h2', hash: 'h3'}}),
       (told:Notice {{id: 'N-C-F1-webhook', channel: 'webhook', state: 'sent',
                     receiver: 'https://hooks.example.com', body_json: '{{}}', posted_at: {_AT},
                     attempts: 1, sent_at: {_AT}}})
CREATE (b)-[:LOCATED_AT]->(site), (b)-[:HAS_FLOOR]->(fl), (fl)-[:HAS_ZONE]->(z), (fl)-[:HAS_ZONE]->(z2),
       (z)-[:HAS_ROOM]->(gr), (ets)-[:SERVES_BUILDING]->(b), (ch)-[:CHW_SUPPLIES]->(ahu),
       (ahu)-[:FEEDS]->(vav), (vav)-[:SERVES]->(z), (ets)-[:CHW_SUPPLIES]->(fcu), (fcu)-[:SERVES]->(z2),
       (m)-[:METERS]->(b), (stay)-[:IN_ROOM]->(gr), (next)-[:IN_ROOM]->(gr),
       (f)-[:DETECTED_BY]->(rule), (f)-[:ON]->(ahu), (f)-[:SYMPTOM_IN]->(z),
       (card)-[:RAISED_FOR]->(f), (card)-[:EXPLAINED_BY]->(j), (j)-[:ABOUT]->(f), (j)-[:RECOMMENDS]->(i),
       (approve)-[:DECIDES]->(card), (approve)-[:AUTHORISES]->(i), (withdraw)-[:DECIDES]->(card),
       (withdraw)-[:SUPERSEDES]->(approve), (i)-[:APPLIED_TO]->(ahu), (i)-[:VERIFIED_BY]->(o),
       (o)-[:MEASURED_ON]->(m), (old)-[:ABOUT]->(z), (new)-[:ABOUT]->(z), (new)-[:SUPERSEDES]->(old),
       (e1)-[:PREV]->(e0), (e0)-[:RECORDS]->(card), (e1)-[:RECORDS]->(approve),
       (e2)-[:PREV]->(e1), (e3)-[:PREV]->(e2), (e2)-[:RECORDS]->(old), (e3)-[:RECORDS]->(new),
       (old)-[:FROM]->(e2), (new)-[:FROM]->(e3), (old)-[:CLOSED_BY]->(e3), (told)-[:NOTICE_OF]->(card)
"""
"""One of every kind of node and relationship schema 2.1.0 knows, campus and hotel, all valid."""

_VECTOR = "vector([1.0] + [i IN range(2, 384) | 0.0], 384, FLOAT32)"
DESCRIBED = f"""
MATCH (ahu:AHU {{id: 'AHU-1'}})
CREATE (:SearchEntry {{id: 'SE-AHU-1', kind: 'equipment', title: 'AHU-1', text: 'AHU-1 air handling unit',
                      embedding: {_VECTOR}, primary_label: 'SearchEntry'}})-[:DESCRIBES]->(ahu)
"""
"""A search entry, written once the node it describes is Addressable."""


def _well_formed(conn: relate.Connection) -> relate.Connection:
    conn.execute(WELL_FORMED).consume()
    stamp_labels(conn)
    conn.execute(DESCRIBED).consume()
    return conn


@pytest.fixture
def db() -> relate.Connection:
    return _well_formed(open_store(":memory:"))


def _violations(db: relate.Connection) -> dict[str, int]:
    return {check.id: len(db.execute(check.statement).fetchall()) for check in CHECKS}


def test_the_ci_gate_runs_33_checks() -> None:
    assert len(CHECKS) == 33


def test_well_formed_store_passes_every_check(db: relate.Connection) -> None:
    assert _violations(db) == dict.fromkeys(BY_ID, 0)


def test_broken_building_is_reported(db: relate.Connection) -> None:
    db.execute("CREATE (:VAV {id: 'VAV-orphan'}), (:Zone {id: 'Z-orphan'})").consume()
    found = _violations(db)
    assert found["check_vav_without_zone"] == 1
    assert found["check_zone_without_supply"] == 1


DEFECTS: dict[str, tuple[str, int]] = {
    "check_guest_room_is_room": (
        "CREATE (:GuestRoom {number: '102'}) WITH 1 AS x MATCH (g:GuestRoom {id: 'R101'}) SET g.number = ' '",
        2,
    ),
    "check_finding_has_label": (
        "CREATE (:Anomaly {id: 'A-M-2026-12-01', day: date('2026-12-01'), residual_kwh: 9.5, "
        "status: 'open'}), (:Finding {id: 'X1', status: 'open'}), "
        "(:Fault:Anomaly:Finding {id: 'X2', status: 'open', day: date('2026-12-01'), residual_kwh: 1.0})",
        3,
    ),
    "check_addressable_missing": ("CREATE (:Zone {id: 'Z-unstamped'})", 1),
    "check_primary_label": (
        "CREATE (:Zone:Addressable {id: 'Z3', primary_label: 'Room'}), "
        "(:Zone:Addressable {id: 'Z4', primary_label: 'Addressable'}) "
        "WITH 1 AS x MATCH (g:GuestRoom) SET g.primary_label = 'Room'",
        3,
    ),
    "check_no_personal_data": (
        "MATCH (s:RoomStay {id: 'RS-R101-2026-12-01'})-[r:IN_ROOM]->() "
        "SET s.name = 'A. Guest', s.Guest_Phone = '+974', r.booking_ref = 'PMS-1' "
        "WITH 1 AS x MATCH (b:Building) SET b.contact_email = 'a@b.c'",
        4,
    ),
    "check_stays_do_not_overlap": (
        "MATCH (r:Room {id: 'R101'}) CREATE (:RoomStay {id: 'RS-R101-2026-12-02', status: 'rented', "
        "arrive: date('2026-12-02'), depart: date('2026-12-05')})-[:IN_ROOM]->(r), "
        "(:RoomStay {id: 'RS-R101-inverted', status: 'out_of_order', arrive: date('2026-12-09'), "
        "depart: date('2026-12-09')})-[:IN_ROOM]->(r)",
        3,
    ),
    "check_undeclared_endpoints": (
        "MATCH (z:Zone {id: 'Z1'}), (z2:Zone {id: 'Z2'}), (m:Meter), (f:Fault) "
        "CREATE (z)-[:SERVES]->(z2), (m)-[:CHW_SUPPLIES]->(z), (f)-[:SUPERSEDES]->(f)",
        3,
    ),
    "check_supersedes_same_label": (
        "MATCH (d:Decision {id: 'D-cmd-1'}), (w:Decision {id: 'D-cmd-2'}), (n:Feedback {id: 'FB-1'}) "
        "CREATE (d)-[:SUPERSEDES]->(w), (d)-[:SUPERSEDES]->(n)",
        3,
    ),
    "check_feedback_validity": (
        f"MATCH (old:Feedback {{id: 'FB-1'}}), (new:Feedback {{id: 'FB-2'}}) "
        f"SET new.valid_to = {_AT}, old.closed_reason = 'outdated' "
        f"CREATE (:Feedback {{id: 'FB-3', kind: 'note', text: 't', valid_from: {_AT}, recorded_at: {_AT}, "
        f"by_role: 'operator', scope: 'zone', review_at: date('2026-12-09'), "
        f"closed_at: {_LATER}}})",
        4,
    ),
    "check_one_card_per_finding": (
        f"MATCH (f:Fault {{id: 'F1'}}) "
        f"CREATE (:InboxItem {{id: 'C-F1-again', state: 'new', opened_at: {_AT}, "
        f"text_source: 'fallback', rank: 2}})-[:RAISED_FOR]->(f), "
        f"(:InboxItem {{id: 'C-none', state: 'new', opened_at: {_AT}, text_source: 'fallback', rank: 3}})",
        2,
    ),
    "check_ledger_chain_shape": (
        f"MATCH (e0:LedgerEvent {{seq: 0}}), (e1:LedgerEvent {{seq: 1}}) "
        f"CREATE (e4:LedgerEvent {{id: 'E-S-4', seq: 4, kind: 'graded', subject: 'J1', at: {_LATER}, "
        f"payload_json: '{{}}', prev_hash: 'h3', hash: 'h4'}})-[:PREV]->(e0), (e0)-[:PREV]->(e1)",
        2,
    ),
    "check_feedback_provenance": (
        # FB-1 loses its FROM; the open FB-2 gains a second FROM and a CLOSED_BY.
        "MATCH (:Feedback {id: 'FB-1'})-[from:FROM]->(), (new:Feedback {id: 'FB-2'}), "
        "(e1:LedgerEvent {id: 'E-S-1'}) "
        "DELETE from CREATE (new)-[:FROM]->(e1), (new)-[:CLOSED_BY]->(e1)",
        3,
    ),
    "check_outcome_measured_on": (
        "MATCH (i:Intervention) CREATE (i)-[:VERIFIED_BY]->(:Outcome {id: 'I1-outcome-2', saved_kwh: 2.0}) "
        "WITH 1 AS x MATCH (o:Outcome {id: 'I1-outcome'}) SET o.meter = 'M-other'",
        2,
    ),
    "check_judgment_has_action": (
        "CREATE (:Judgment {id: 'J-new', model: 'm', claim: 'c', "
        "created_at: datetime('2026-12-06T08:00:00[Asia/Qatar]')}), "
        "(:Judgment {id: 'J-old', model: 'm', claim: 'c', "
        "created_at: datetime('2026-11-28T08:00:00[Asia/Qatar]')})",
        1,
    ),
    "check_feedback_scope": (
        f"MATCH (a:AHU), (b:Building) CREATE (n:Feedback {{id: 'FB-unit', kind: 'false_alarm', text: 't', "
        f"valid_from: {_AT}, recorded_at: {_AT}, by_role: 'engineer', scope: 'zone', "
        f"review_at: date('2026-12-09')}})-[:ABOUT]->(a), (n)-[:ABOUT]->(b)",
        1,
    ),
    "check_feedback_review_at": (
        f"CREATE (:Feedback {{id: 'FB-forever', kind: 'expected', text: 't', valid_from: {_AT}, "
        f"recorded_at: {_AT}, by_role: 'operator', scope: 'site'}})",
        1,
    ),
    "check_supersedes_same_role": (
        f"MATCH (old:Feedback {{id: 'FB-2'}}), (z:Zone {{id: 'Z1'}}) "
        f"CREATE (n:Feedback {{id: 'FB-other-role', kind: 'confirm', text: 'It is a real fault', "
        f"valid_from: {_LATER}, recorded_at: {_LATER}, by_role: 'engineer', scope: 'zone', "
        f"review_at: date('2026-12-09')}})-[:SUPERSEDES]->(old), (n)-[:ABOUT]->(z)",
        1,
    ),
    "check_safety_floor_never_suppressed": ("MATCH (c:InboxItem) SET c.state = 'suppressed'", 1),
    "check_notice_of_card": (
        # A second notice of the card by a channel that does not exist, one of no card, and the
        # well-formed one marked sent without its time.
        f"MATCH (c:InboxItem {{id: 'C-F1'}}), (n:Notice {{id: 'N-C-F1-webhook'}}) "
        f"REMOVE n.sent_at "
        f"CREATE (:Notice {{id: 'N-C-F1-email', channel: 'email', state: 'sent', receiver: 'x', "
        f"body_json: '{{}}', posted_at: {_AT}, attempts: 1, sent_at: {_AT}}})-[:NOTICE_OF]->(c), "
        f"(:Notice {{id: 'N-nothing-file', channel: 'file', state: 'pending', receiver: 'notices.jsonl', "
        f"body_json: '{{}}', posted_at: {_AT}, attempts: 0}})",
        3,
    ),
    "check_search_entry_target": (
        f"MATCH (e:SearchEntry), (z:Zone {{id: 'Z1'}}) CREATE (e)-[:DESCRIBES]->(z) "
        f"CREATE (:SearchEntry {{id: 'SE-gone', kind: 'room', title: 'Gone', text: 'gone', "
        f"embedding: {_VECTOR}, primary_label: 'SearchEntry'}})",
        2,
    ),
    "check_dismiss_has_reason": (
        f"MATCH (c:InboxItem) "
        f"CREATE (:Decision {{id: 'D-cmd-9', kind: 'dismiss', role: 'operator', at: {_AT}, "
        f"command_id: 'cmd-9', reason_code: 'busy'}})-[:DECIDES]->(c), "
        f"(:Decision {{id: 'D-cmd-10', kind: 'dismiss', role: 'operator', at: {_AT}, command_id: 'cmd-10'}})",
        2,
    ),
}
"""Per schema 2.x check: a write the graph type allows that breaks it, and the rows it reports."""


TOPOLOGY_CHECKS = {
    "check_building_without_cooling_source",
    "check_day_profile_dimension",
    "check_fault_resolution",
    "check_meter_unattached",
    "check_point_without_stream",
    "check_room_without_zone",
    "check_schedule_versions",
    "check_vav_without_zone",
    "check_zone_without_supply",
}
"""The checks schema 1.x had; their defects are in this file and tests/stores/test_invariants.py."""

PORTFOLIO_CHECKS = {
    "check_portfolio_aggregates_only",
    "check_portfolio_links_back",
    "check_portfolio_tallies",
}
"""The portfolio store's checks; their defects are in tests/stores/test_portfolio.py."""


def test_every_schema_2_check_has_a_defect() -> None:
    assert set(DEFECTS) == set(BY_ID) - TOPOLOGY_CHECKS - PORTFOLIO_CHECKS


@pytest.mark.parametrize("check_id", sorted(DEFECTS))
def test_each_check_reports_its_defect(db: relate.Connection, check_id: str) -> None:
    statement, rows = DEFECTS[check_id]
    db.execute(statement).consume()
    assert len(db.execute(BY_ID[check_id].statement).fetchall()) == rows


def test_a_guest_room_without_its_number_is_refused_on_write(db: relate.Connection) -> None:
    with pytest.raises(relate.Error):
        db.execute("CREATE (:GuestRoom:Room {id: 'R102'})").consume()


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_check_stores_command(tmp_path: Path) -> None:
    work = tmp_path / "work"
    _well_formed(open_store(work)).close()
    clone(work, tmp_path / "bundles" / "good.rl")
    result = CliRunner().invoke(app, ["check-stores", "--stores", str(tmp_path / "bundles")])
    assert result.exit_code == 0, result.output
    assert "pass" in result.output
