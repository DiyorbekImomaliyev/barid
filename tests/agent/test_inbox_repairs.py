"""The repair comes first: a card's action names its place as the title does and leads with a repair."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import relate

from barid.agent.inbox import rule_action, setback_limits
from barid.fdd.config import FddConfig
from barid.fdd.hotel_rules import UNSOLD_EXHAUST_REPAIR
from barid.fdd.rules import ALL_RULES
from barid.fdd.spec import Diagnosis

REPO = Path(__file__).resolve().parents[2]
STORES = [REPO / "stores" / f"{name}.rl" for name in ("qa-doh-campus", "qa-doh-hotel")]

REPAIRS = [
    "Restore the weekend schedule on {place}",
    "Load the holiday calendar into the controller of {place}",
    "Release the manual override on {place}",
]
WEEKEND: dict[str, object] = {
    "repairs": REPAIRS,
    "causes": ["weekly schedule includes the weekend", "holiday calendar not loaded", "manual override"],
    "diagnosis": Diagnosis.SCHEDULE,
    "thresholds": None,
}

_IDS = """
MATCH (n) WHERE n:Zone OR n:Room OR n:GuestRoom OR n:AHU OR n:MAU OR n:VAV OR n:FCU OR n:ETS OR n:Meter
   OR n:Building OR n:Floor OR n:Collection
RETURN n.id AS id LIMIT 100000
"""
_CARDS = """
MATCH (c:InboxItem)-[:RAISED_FOR|COVERS]->(:Finding)-[:DETECTED_BY]->(r:Rule)
RETURN c.id AS card, c.recommended_action AS action, c.summary AS summary,
       collect(DISTINCT r.repairs[0]) AS repairs, collect(DISTINCT r.diagnosis) AS diagnoses
"""
"""Each card with the first repair of every rule among its findings: the action leads with one,
unless the card names a likelier cause (a humid room the night after a check-out)."""


def test_every_rule_names_one_repair_for_each_cause() -> None:
    for rule in ALL_RULES:
        assert len(rule.repairs) == len(rule.causes), rule.id
        for repair in rule.repairs:
            assert repair.count("{place}") == 1, (rule.id, repair)
            assert repair[:1].isupper() and not repair.endswith("."), (rule.id, repair)


def test_the_action_leads_with_the_most_likely_repair_on_the_place_the_title_names() -> None:
    action = rule_action(WEEKEND, "Administration air unit 1", "the unit")
    assert action == (
        "Restore the weekend schedule on Administration air unit 1; if that is not it: load the "
        "holiday calendar into the controller of the unit, or release the manual override on the unit."
    )
    single = rule_action(WEEKEND | {"repairs": REPAIRS[:1]}, "Library air unit 2", "the unit")
    assert single == "Restore the weekend schedule on Library air unit 2."
    unrepaired = rule_action(WEEKEND | {"repairs": None}, "Library air unit 2", "the unit")
    assert unrepaired.startswith("Check Library air unit 2; the likely causes are weekly schedule")


def test_a_guest_room_setback_states_the_limits_its_rule_carries() -> None:
    config = FddConfig()
    room = config.guest_room
    thresholds = json.dumps(config.model_dump(mode="json"), sort_keys=True)
    setback = WEEKEND | {"diagnosis": Diagnosis.SETBACK, "thresholds": thresholds}
    limits = setback_limits(setback)
    assert limits is not None
    assert f"{room.humidity_alarm_pct:g} % humidity" in limits and f"{room.pre_arrival_min} minutes" in limits
    assert rule_action(setback, "Room 1005", "the room").endswith(limits)
    assert limits not in rule_action(WEEKEND | {"thresholds": thresholds}, "Room 1005", "the room")


@pytest.mark.parametrize("store", STORES, ids=lambda p: p.stem)
def test_every_card_action_starts_with_its_repair_and_names_no_id(store: Path) -> None:
    if not store.exists():
        pytest.skip(f"{store.name} not built")
    db = relate.connect(str(store), read_only=True)
    ids = {str(r["id"]) for r in db.execute(_IDS).fetchall()}
    cards = [dict(r) for r in db.execute(_CARDS).fetchall()]
    db.close()
    assert cards
    for card in cards:
        action = str(card["action"])
        words = set(re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]*[A-Za-z0-9]", action))
        assert not words & ids, (card["card"], words & ids)
        if "the night after a check-out" in str(card["summary"]):
            assert action.startswith(UNSOLD_EXHAUST_REPAIR.split("{place}", 1)[0]), (card["card"], action)
            continue
        verbs = {str(r).split(" ", 1)[0] for r in card["repairs"] if r}
        assert any(action.startswith(f"{v} ") for v in verbs), (card["card"], action)
        if Diagnosis.SETBACK in card["diagnoses"]:
            assert "% humidity" in action and "minutes before a guest arrives" in action, card["card"]
