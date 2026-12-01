"""The order of Today, its titles and its values, stated on a small graph.

A library with five findings: three still open on the last day, two ended. The open ones go
first, by kWh a year; a safety-floor finding is lifted above an open finding of a non-safety
rule with a lower severity, even one with a number; the ended ones follow, newest first. Every
title is a place's name and a phrase, with no ids; no value is an estimate of zero.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import relate
from jsonschema import Draft202012Validator

from barid.agent.inbox import (
    CardDraft,
    _Value,  # pyright: ignore[reportPrivateUsage]
    build_cards,
    effect_text,
    place_name,
    rank_cards,
    read_cards,
    shown_work_order,
)
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.store import open_store

CARD_SCHEMA = Draft202012Validator(
    json.loads((Path(QUERIES) / "contract" / "inbox_card.schema.json").read_text(encoding="utf-8"))
)

GRAPH = """
CREATE (s:Site {id: 'S', name: 'Campus', tz: 'Asia/Qatar', simulated: true}),
       (b:Building {id: 'B', name: 'Library', net_area_m2: 2000.0}), (fl:Floor {id: 'B-L1', level: 1}),
       (z1:Zone {id: 'B-L1-Z1', setpoint_c: 23.5, area_m2: 300.0}),
       (z2:Zone {id: 'B-L1-Z2', setpoint_c: 23.5, area_m2: 300.0}),
       (r10:Room {id: 'B-R110', name: 'Classroom 110', use: 'classroom', area_m2: 100.0}),
       (r11:Room {id: 'B-R111', name: 'Classroom 111', use: 'classroom', area_m2: 100.0}),
       (r12:Room {id: 'B-R112', name: 'Classroom 112', use: 'classroom', area_m2: 100.0}),
       (r20:Room {id: 'B-R120', name: 'Reading room', use: 'library', area_m2: 300.0}),
       (c:Course {id: 'C1'}),
       (ahu:AHU {id: 'B-AHU-2', name: 'First floor'}), (vav:VAV {id: 'B-VAV-1'}), (ets:ETS {id: 'ETS-B'}),
       (m:Meter {id: 'B-M-CHW', kind: 'chilledwater', unit: 'kWh_th'}),
       (am:Meter {id: 'B-AHU-2-M-CHW', kind: 'chilledwater', unit: 'kWh_th'})
CREATE (b)-[:LOCATED_AT]->(s), (b)-[:HAS_FLOOR]->(fl), (fl)-[:HAS_ZONE]->(z1), (fl)-[:HAS_ZONE]->(z2),
       (z1)-[:HAS_ROOM]->(r10), (z1)-[:HAS_ROOM]->(r11), (z1)-[:HAS_ROOM]->(r12), (z2)-[:HAS_ROOM]->(r20),
       (c)-[:SCHEDULED_IN {dow: 1, start_min: 480, end_min: 600}]->(r10),
       (c)-[:SCHEDULED_IN {dow: 1, start_min: 480, end_min: 600}]->(r11),
       (c)-[:SCHEDULED_IN {dow: 1, start_min: 480, end_min: 600}]->(r12),
       (m)-[:METERS]->(b), (am)-[:METERS]->(ahu), (ets)-[:SERVES_BUILDING]->(b),
       (ahu)-[:FEEDS]->(vav), (vav)-[:SERVES]->(z1)
WITH 1 AS one
UNWIND [
  ['zone_overcooled_unscheduled', 'Zone cooled below its setpoint while none of its rooms is scheduled',
   'cooled while empty', false],
  ['zone_too_cold', 'Zone colder than its setpoint while served', 'too cold', true],
  ['ets_low_delta_t', 'Low chilled-water temperature difference at the energy transfer station',
   'chilled-water delta-T too low', false],
  ['ahu_sat_high_cooling_saturated', 'Supply air too warm with the cooling valve fully open',
   'cannot cool its supply air', false]
] AS r
CREATE (:Rule {id: r[0], title: r[1], phrase: r[2], safety_floor: r[3]})
"""

FINDINGS = [
    # id, rule, on, status, level, first seen, last seen, unscheduled cooling (kWh_th) or None
    (
        "F-empty",
        "zone_overcooled_unscheduled",
        "B-L1-Z1",
        "open",
        "medium",
        "2026-09-06",
        "2026-10-29",
        4000.0,
    ),
    ("F-cold", "zone_too_cold", "B-L1-Z2", "open", "high", "2026-09-07", "2026-10-30", None),
    ("F-dt", "ets_low_delta_t", "ETS-B", "open", "low", "2026-06-14", "2026-10-31", None),
    (
        "F-coil",
        "ahu_sat_high_cooling_saturated",
        "B-AHU-2",
        "resolved",
        "critical",
        "2025-06-08",
        "2025-07-13",
        None,
    ),
    (
        "F-winter",
        "zone_overcooled_unscheduled",
        "B-L1-Z1",
        "resolved",
        "high",
        "2026-01-11",
        "2026-02-08",
        0.5,
    ),
]

_FAULT = """
MATCH (r:Rule {id: $rule}), (on {id: $on})
CREATE (f:Fault:Finding {id: $id, rule_id: $rule, status: $status, severity: 0.5, severity_level: $level,
                         first_seen: datetime($first + 'T07:00:00+03:00[Asia/Qatar]'),
                         detected_at: datetime($first + 'T08:00:00+03:00[Asia/Qatar]'),
                         last_seen: datetime($last + 'T14:00:00+03:00[Asia/Qatar]'),
                         note: 'Rule note.', unscheduled_cooling_kwh: $cooling,
                         unscheduled_cooling_hours: 120,
                         unscheduled_cooling_meter: 'B-AHU-2-M-CHW', unscheduled_cooling_share: 0.5})
CREATE (f)-[:DETECTED_BY]->(r), (f)-[:ON]->(on)
WITH f WHERE f.status <> 'open'
CREATE (:Judgment {id: 'J-' + f.id, model: 'none', claim: 'It happened.', recommended_action: 'Check it.'})
       -[:ABOUT]->(f)
"""


@pytest.fixture
def library() -> Iterator[relate.Connection]:
    db = open_store(":memory:")
    db.execute(GRAPH).consume()
    for fid, rule, on, status, level, first, last, cooling in FINDINGS:
        params = {"id": fid, "rule": rule, "on": on, "status": status, "level": level}
        db.execute(_FAULT, {**params, "first": first, "last": last, "cooling": cooling}).consume()
    yield db
    db.close()


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


def test_today_puts_open_findings_first_and_lifts_a_safety_floor(
    library: relate.Connection, catalog: Catalog
) -> None:
    build_cards(library, catalog)
    cards = read_cards(library, catalog)
    for card in cards:
        assert not list(CARD_SCHEMA.iter_errors(card)), card["id"]
    # F-cold (safety floor, high, no number) rises above F-empty (medium, with a number); F-dt has
    # no number and the lowest severity. The ended ones follow, the newest first.
    assert [c["finding"]["id"] for c in cards] == ["F-cold", "F-empty", "F-dt", "F-winter", "F-coil"]
    assert [c["title"] for c in cards] == [
        "Reading room too cold",
        "Classrooms 110\N{EN DASH}112 cooled while empty",
        "Library cooling station chilled-water delta-T too low",
        "Classrooms 110\N{EN DASH}112 cooled while empty",
        "Library air unit 2 cannot cool its supply air",
    ]
    by_id = {c["finding"]["id"]: c for c in cards}
    assert by_id["F-empty"]["where"]["place"] == "Classrooms 110\N{EN DASH}112"
    assert by_id["F-empty"]["finding"]["rule_title"].startswith("Zone cooled below its setpoint")


def test_no_value_is_an_estimate_of_zero(library: relate.Connection, catalog: Catalog) -> None:
    build_cards(library, catalog)
    values = {c["finding"]["id"]: c["value"] for c in read_cards(library, catalog)}
    empty = values["F-empty"]
    assert empty["basis"] == "estimate" and empty["kwh"] and empty["kwh"] > 0
    assert empty["low"] < empty["kwh"] < empty["high"]
    assert empty["period"].startswith("per year if it continues")
    assert "B-AHU-2-M-CHW delivered in this finding's unscheduled hours" in empty["note"]
    for finding in ("F-cold", "F-dt", "F-coil", "F-winter"):
        none = values[finding]
        assert none["basis"] == "none" and none["kwh"] is None, finding
        assert none["note"] and none["note"].count(".") == 1, f"{finding}: one plain sentence"
    assert "almost no cooling" in values["F-winter"]["note"]
    assert "no unit with its own chilled-water meter serves this zone" in values["F-cold"]["note"]


def test_the_effect_is_one_short_sentence(library: relate.Connection, catalog: Catalog) -> None:
    build_cards(library, catalog)
    for card in read_cards(library, catalog):
        text = card["effect_text"]
        assert "\n" not in text and len(text.split()) <= 20 and text.endswith(".")
        assert card["work_order_shown"] in text and "never touches" not in text
        assert card["work_order_shown"] == shown_work_order(card["work_order"])
    assert (shown_work_order("INT-e8ced5148a09"), shown_work_order("WO-1")) == ("WO-e8ced5148a09", "WO-1")
    assert (
        effect_text("WO-1", sized=True)
        == "If you approve, work order WO-1 opens and Barid starts measuring the saving."
    )
    joined = effect_text("INT-1", sized=False, opens=False)
    assert joined.startswith("If you approve, this card joins open work order WO-1;")
    assert len(joined.split()) <= 20
    for opens in (True, False):
        unseen = effect_text("WO-1", sized=True, opens=opens, metered=False)
        assert "measuring" not in unseen and "watches whether the finding stops" in unseen, unseen
        assert "no meter sees it" in unseen and "WO-1" in unseen and len(unseen.split()) <= 20, unseen


@pytest.mark.parametrize(
    ("kind", "entity", "rooms", "expected"),
    [
        ("Zone", "Z", ["Classroom 110", "Classroom 111", "Classroom 112"], "Classrooms 110\N{EN DASH}112"),
        ("Zone", "Z", ["Faculty office 108", "Faculty office 109"], "Faculty offices 108\N{EN DASH}109"),
        ("Zone", "Z", ["Group study 202", "Group study 204"], "Group studies 202 and 204"),
        ("Zone", "Z", ["Office 003", "Office 004", "Office 005"], "Offices 003\N{EN DASH}005"),
        ("Zone", "Z", ["Computer laboratory"], "Computer laboratory"),
        ("Zone", "Z", ["Board room", "Office 1"], "Board room and 1 more rooms"),
        ("Zone", "Z", [], "Library zone"),
        ("AHU", "LIB-AHU-1", [], "Library air unit 1"),
        ("FCU", "LIB-L0-Z3-FCU", [], "Library fan-coil unit"),
        ("ETS", "ETS-LIB", [], "Library cooling station"),
    ],
)
def test_a_place_is_named_from_the_graph(kind: str, entity: str, rooms: list[str], expected: str) -> None:
    assert place_name(kind, entity, rooms=rooms, building="Library") == expected


def test_a_meter_is_named_by_its_building_and_kind() -> None:
    assert place_name("Meter", "LIB-M-CHW", building="Library", meter_kind="chilledwater") == (
        "Library chilled-water meter"
    )
    assert place_name("AHU", "AHU-2") == "Air unit 2"


def test_rank_never_puts_a_safety_floor_below_a_lower_severity_finding() -> None:
    def draft(finding: str, level: str, *, floor: bool, kwh: float | None, status: str = "open") -> CardDraft:
        return CardDraft(
            finding=finding,
            status=status,
            safety_floor=floor,
            opened_at="2026-10-01T00:00:00+03:00",
            last_seen="2026-10-30T00:00:00+03:00",
            judgment=None,
            title=finding,
            place=None,
            summary=finding,
            recommended_action="Check.",
            work_order="WO-1",
            effect_text="",
            severity=level,
            site=None,
            building=None,
            zone=None,
            unit=None,
            meter=None,
            zones=[],
            simulated=True,
            value=_value(kwh),
        )

    drafts = [
        draft("big-low", "low", floor=False, kwh=9000.0),
        draft("mid-high", "high", floor=False, kwh=500.0),
        draft("floor-medium", "medium", floor=True, kwh=None),
        draft("none-critical", "critical", floor=False, kwh=None),
    ]
    order = [d.finding for d in rank_cards(drafts)]
    # The medium safety floor rises just above big-low, the first lower-severity finding above it;
    # the others keep their kWh order, and the unsized critical one stays last.
    assert order == ["floor-medium", "big-low", "mid-high", "none-critical"]
    ended = draft("ended-critical", "critical", floor=True, kwh=None, status="resolved")
    assert [d.finding for d in rank_cards([ended, *drafts])][-1] == "ended-critical"


def _value(kwh: float | None) -> _Value:
    """The card's value record, built directly so the rank test needs no graph."""
    if kwh is None:
        return _Value(what="saving", basis="none", note="No number.")
    return _Value(what="saving", basis="estimate", kwh=kwh, per_year=True)
