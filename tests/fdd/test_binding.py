"""Binding queries: every rule has one, it honours its rule's role contract, and it is portable."""

from __future__ import annotations

from pathlib import Path

import pytest
import relate

from barid.catalog import Query
from barid.fdd.binding import BindingError, bind, rule_phrases, rule_queries, stream_units
from barid.fdd.rules import ALL_RULES, REGISTRY, rules_for

QUERIES = rule_queries()


def test_every_rule_has_a_documented_binding_query_and_vice_versa() -> None:
    assert set(QUERIES) == {rule.id for rule in ALL_RULES}
    for query in QUERIES.values():
        assert "equipment" in query.params, query.id
        assert "LIMIT" in query.statement, query.id


def test_each_binding_states_whether_its_rule_is_a_safety_floor() -> None:
    floors = {rule.id for rule in ALL_RULES if rule.safety_floor}
    assert floors == {"zone_too_cold", "zone_too_warm", "guest_room_humidity_high"}
    for rule in ALL_RULES:
        assert QUERIES[rule.id].meta.get("safety_floor") is rule.safety_floor, rule.id


def test_each_rule_file_gives_the_short_phrase_a_card_title_ends_with() -> None:
    phrases = rule_phrases()
    assert set(phrases) == {rule.id for rule in ALL_RULES}
    for rule, phrase in phrases.items():
        assert 1 <= len(phrase.split()) <= 6, rule
        assert phrase == phrase.strip() and phrase[0].islower(), f"{rule}: it follows a place's name"


def test_each_binding_returns_exactly_the_rule_roles(campus: relate.Connection) -> None:
    for rule in REGISTRY:
        rows = campus.execute(QUERIES[rule.id].statement, {"equipment": None}).fetchall()
        assert rows, f"{rule.id} did not bind on the fixture campus"
        for row in rows:
            assert set(row["roles"]) == set(rule.roles), rule.id


def test_bindings_on_the_fixture_campus(campus: relate.Connection) -> None:
    bindings = bind(campus, REGISTRY, QUERIES)
    by_rule: dict[str, list[str]] = {}
    for b in bindings:
        by_rule.setdefault(b.rule.id, []).append(b.equipment_id)
    assert by_rule["ahu_sat_high_cooling_saturated"] == ["A1"]
    assert by_rule["zone_too_cold"] == ["Z1", "Z2"]
    assert by_rule["vav_damper_feedback_mismatch"] == ["V1"]
    assert by_rule["ets_low_delta_t"] == ["E1"]
    r19 = next(b for b in bindings if b.rule.id == "ahu_sat_high_cooling_saturated")
    assert r19.roles["fan"] == "fan", "the return fan must not be bound as the supply fan"
    assert r19.roles["sat"] == "sat", "unreliable points must never be bound"
    assert r19.params == {"min_oa_damper": 0.1}
    weekend = next(b for b in bindings if b.rule.id == "ahu_cooling_on_weekend")
    assert weekend.params["tz"] == "Asia/Qatar"
    assert weekend.params["slots"] == [
        {"dow": 1, "start_min": 480, "end_min": 600, "regime": None, "summer": None}
    ]
    assert by_rule["zone_overcooled_unscheduled"] == ["Z1", "Z2"], "office zones are never timetabled"
    assert len(weekend.params["closures"]) == 1  # pyright: ignore[reportArgumentType]


def test_rules_do_not_bind_where_the_graph_lacks_their_points(campus: relate.Connection) -> None:
    campus.execute("MATCH (p:Point) WHERE p.stream_id IN ['ccv_pos', 'oad_pos'] DETACH DELETE p").consume()
    bound = {b.rule.id for b in bind(campus, REGISTRY, QUERIES)}
    assert "ahu_cooling_valve_not_closing" not in bound
    assert "ahu_oa_damper_feedback_mismatch" not in bound
    assert "ahu_sat_high_cooling_saturated" in bound


def test_equipment_filter(campus: relate.Connection) -> None:
    assert bind(campus, rules_for(["zone_too_cold"]), QUERIES, equipment=["Z2"])[0].equipment_id == "Z2"


def _fake(statement: str) -> Query:
    return Query(
        id="zone_too_cold", title="t", description="d", statement=statement, path=Path(), kind="rules"
    )


def test_contract_violations_are_reported(campus: relate.Connection) -> None:
    (rule,) = rules_for(["zone_too_cold"])
    with pytest.raises(BindingError, match="no binding query"):
        bind(campus, [rule], {})
    undeclared = _fake(
        "RETURN 'Z1' AS equipment, {zone_temp: 'a', fan: 'b', bogus: 'c'} AS roles, {} AS params"
    )
    with pytest.raises(BindingError, match="undeclared"):
        bind(campus, [rule], {rule.id: undeclared})
    missing = _fake("RETURN 'Z1' AS equipment, {zone_temp: 'a', fan: null} AS roles, null AS params")
    with pytest.raises(BindingError, match="lacks required"):
        bind(campus, [rule], {rule.id: missing})


def test_stream_units_come_from_the_graph(campus: relate.Connection) -> None:
    campus.execute("MATCH (p:Point {stream_id: 'ccv_cmd'}) SET p.unit = '%'").consume()
    assert stream_units(campus, ["ccv_cmd", "sat", "nope"]) == {"ccv_cmd": "%"}
