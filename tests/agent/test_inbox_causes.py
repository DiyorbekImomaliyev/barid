"""One card per cause: symptoms of one cause share a card, and its value counts the same hours once."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator

import pytest
import relate

from barid.agent.inbox import (
    _Value,  # pyright: ignore[reportPrivateUsage]
    build_cards,
    cause_value,
    draft_cards,
    read_cards,
)
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.fdd.groups import Symptom, group_by_cause
from barid.mv.impact import ImpactFactors
from barid.store import open_store

TZ = dt.timezone(dt.timedelta(hours=3))

GRAPH = """
CREATE (s:Site {id: 'S', name: 'Campus', tz: 'Asia/Qatar', simulated: true}),
       (b:Building {id: 'B', name: 'Library'}), (fl:Floor {id: 'B-L1', level: 1}),
       (z1:Zone {id: 'B-L1-Z1', area_m2: 300.0}), (z2:Zone {id: 'B-L1-Z2', area_m2: 300.0}),
       (r10:Room {id: 'B-R110', name: 'Classroom 110'}), (r11:Room {id: 'B-R111', name: 'Classroom 111'}),
       (r20:Room {id: 'B-R120', name: 'Reading room'})
CREATE (b)-[:LOCATED_AT]->(s), (b)-[:HAS_FLOOR]->(fl), (fl)-[:HAS_ZONE]->(z1), (fl)-[:HAS_ZONE]->(z2),
       (z1)-[:HAS_ROOM]->(r10), (z1)-[:HAS_ROOM]->(r11), (z2)-[:HAS_ROOM]->(r20)
WITH 1 AS one
UNWIND [
  ['zone_rule_empty', 'cooled while empty', 'overcooling', false],
  ['zone_rule_cold', 'too cold', 'overcooling', true],
  ['zone_rule_warm', 'too warm', 'comfort', true]
] AS r
CREATE (:Rule {id: r[0], title: r[1], phrase: r[1], diagnosis: r[2], safety_floor: r[3]})
"""

_FAULT = """
MATCH (r:Rule {id: $rule}), (on {id: $on})
CREATE (f:Fault:Finding {id: $id, rule_id: $rule, status: $status, severity_level: 'medium',
                         first_seen: datetime($first + 'T07:00:00+03:00[Asia/Qatar]'),
                         detected_at: datetime($first + 'T08:00:00+03:00[Asia/Qatar]'),
                         last_seen: datetime($last + 'T14:00:00+03:00[Asia/Qatar]'),
                         note: 'Rule note.', unscheduled_cooling_kwh: $cooling,
                         unscheduled_cooling_hours: 120, unscheduled_cooling_meter: 'B-M-CHW',
                         unscheduled_cooling_share: 0.5})
CREATE (f)-[:DETECTED_BY]->(r), (f)-[:ON]->(on)
"""

FINDINGS = [
    # id, rule, zone, status, first seen, last seen, unscheduled cooling (kWh_th)
    ("F-empty", "zone_rule_empty", "B-L1-Z1", "resolved", "2026-01-04", "2026-02-08", 4000.0),
    ("F-cold", "zone_rule_cold", "B-L1-Z1", "resolved", "2026-01-11", "2026-02-01", 1000.0),
    ("F-warm", "zone_rule_warm", "B-L1-Z1", "resolved", "2026-01-11", "2026-02-01", None),
    ("F-other", "zone_rule_empty", "B-L1-Z2", "resolved", "2026-01-04", "2026-02-08", 2000.0),
    ("F-later", "zone_rule_empty", "B-L1-Z1", "resolved", "2026-04-05", "2026-04-20", 3000.0),
]


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


@pytest.fixture
def campus() -> Iterator[relate.Connection]:
    db = open_store(":memory:")
    db.execute(GRAPH).consume()
    for fid, rule, on, status, first, last, cooling in FINDINGS:
        params = {"id": fid, "rule": rule, "on": on, "status": status, "cooling": cooling}
        db.execute(_FAULT, params | {"first": first, "last": last}).consume()
    db.execute(
        "MATCH (f:Finding) CREATE (:Judgment {id: 'J-' + f.id, model: 'none', claim: 'Seen.'})-[:ABOUT]->(f)"
    ).consume()
    yield db
    db.close()


def _at(day: str) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{day}T07:00:00").replace(tzinfo=TZ)


def _symptom(fid: str, on: str, *, status: str = "open", rule: str = "r") -> Symptom:
    return Symptom(
        id=fid,
        rule=rule,
        diagnosis="overcooling",
        status=status,
        safety_floor=False,
        first_seen=_at("2026-09-06"),
        last_seen=_at("2026-10-29"),
        on=on,
        zone=True,
    )


def _value(kwh: float, *, per_year: bool = True) -> _Value:
    return _Value(
        what="saving",
        basis="estimate",
        kwh=kwh,
        low=kwh * 0.5,
        high=kwh * 1.5,
        qar=kwh / 10,
        tco2=kwh / 1000,
        period="per year if it continues, at its rate since 06 Sep 2026",
        note="Estimated from the meter.",
        per_year=per_year,
    )


NONE = _Value(what="saving", basis="none", note="Barid cannot size it.")


def test_two_symptoms_on_one_place_count_its_hours_once() -> None:
    parts = [
        (_symptom("a", "Z1"), "cooled while empty", _value(3000.0)),
        (_symptom("b", "Z1"), "too cold", _value(1000.0)),
    ]
    value = cause_value(parts, lead=NONE, still_open=True, span="6 Sep 2026 to 29 Oct 2026")
    assert (value.kwh, value.low, value.high) == (3000.0, 1500.0, 4500.0), "the larger, never the sum"
    assert value.note is not None and "not their sum" in value.note
    assert "cooled while empty 3,000 kWh and too cold 1,000 kWh" in value.note


def test_zones_add_up_each_counted_once_by_its_larger_symptom() -> None:
    parts = [
        (_symptom("a", "Z1"), "cooled while empty", _value(50.0)),
        (_symptom("b", "Z1"), "too cold", _value(20.0)),
        (_symptom("c", "Z2"), "cooled while empty", _value(5.0)),
        (_symptom("d", "Z2"), "too cold", _value(8.0)),
    ]
    value = cause_value(parts, lead=NONE, still_open=True, span="6 Sep 2026 to 29 Oct 2026")
    assert value.kwh == 58.0 and value.low == 29.0 and value.high == 87.0 and value.per_year
    # The money follows the summed kWh at the tariff, not the sum of each zone's rounded money.
    assert value.qar == round(58.0 * ImpactFactors().tariff_qar_per_kwh) and value.source is None
    assert value.note is not None and "each zone counted once" in value.note


def test_an_open_cause_counts_only_its_open_symptoms_and_none_keeps_the_reason() -> None:
    parts = [
        (_symptom("a", "Z1"), "cooled while empty", _value(40.0)),
        (_symptom("b", "Z2", status="resolved"), "cooled while empty", _value(900.0, per_year=False)),
    ]
    assert cause_value(parts, lead=NONE, still_open=True, span="x").kwh == 40.0
    nothing = [(_symptom("a", "Z1"), "too cold", NONE)]
    assert cause_value(nothing, lead=NONE, still_open=True, span="x") is NONE


def test_findings_group_by_diagnosis_place_and_episode(campus: relate.Connection, catalog: Catalog) -> None:
    rows = campus.execute(
        "MATCH (f:Finding)-[:DETECTED_BY]->(r:Rule), (f)-[:ON]->(z) "
        "RETURN f.id AS id, r.id AS rule, r.diagnosis AS diagnosis, f.status AS status, "
        "toString(f.first_seen) AS first, toString(f.last_seen) AS last, z.id AS on ORDER BY id"
    ).fetchall()
    symptoms = [
        Symptom(
            id=r["id"],
            rule=r["rule"],
            diagnosis=r["diagnosis"],
            status=r["status"],
            safety_floor=False,
            first_seen=dt.datetime.fromisoformat(r["first"].split("[")[0]),
            last_seen=dt.datetime.fromisoformat(r["last"].split("[")[0]),
            on=r["on"],
            zone=True,
        )
        for r in rows
    ]
    groups = group_by_cause(campus, catalog, symptoms)
    assert sorted(sorted(f.id for f in g.findings) for g in groups) == [
        ["F-cold", "F-empty"],
        ["F-later"],
        ["F-other"],
        ["F-warm"],
    ], "one place and the same weeks join; another diagnosis, place or episode does not"


def test_a_cause_is_one_card_raised_for_its_lead_and_covering_the_rest(
    campus: relate.Connection, catalog: Catalog
) -> None:
    build_cards(campus, catalog)
    cards = {c["id"]: c for c in read_cards(campus, catalog)}
    card = cards["C-F-empty"]
    assert card["title"] == "Classrooms 110\N{EN DASH}111 cooled while empty and too cold"
    assert [(s["rule"], s["findings"]) for s in card.get("symptoms", [])] == [
        ("zone_rule_empty", 1),
        ("zone_rule_cold", 1),
    ]
    assert card["finding"]["id"] == "F-empty", "an ended cause is raised for the finding seen last"
    assert "C-F-cold" not in cards and len(cards) == 4
    check = (QUERIES / "checks" / "one_card_per_finding.cypher").read_text(encoding="utf-8")
    assert campus.execute(check).fetchall() == []
    covered = campus.execute("MATCH (:InboxItem {id: 'C-F-empty'})-[:COVERS]->(f) RETURN f.id AS f")
    assert [r["f"] for r in covered.fetchall()] == ["F-cold"]


def test_a_cause_holding_a_safety_floor_symptom_is_a_safety_floor_card(
    campus: relate.Connection, catalog: Catalog
) -> None:
    drafts = {d.finding: d for d in draft_cards(campus, catalog)}
    cause = drafts["F-empty"]
    assert cause.card == "C-F-empty" and "F-cold" in cause.covers
    assert cause.safety_floor, "it leads with a waste finding but holds a too-cold one"
    assert not drafts["F-later"].safety_floor and not drafts["F-other"].safety_floor
