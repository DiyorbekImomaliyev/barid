"""The cards section of the hotel report, read from the hotel store the build wrote."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from barid.fdd.estimate import CHECKED_ROOM_RULES
from barid.fdd.hotel import load_truth
from barid.fdd.hotel_cards import NOT_METERED, score_cards
from barid.fdd.hotel_report import hotel_markdown
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
STORE = REPO / "stores" / "qa-doh-hotel.rl"
TRUTH = REPO / "reports" / "twin" / "hotel_ground_truth.json"


@pytest.fixture(scope="module")
def cards() -> dict[str, Any]:
    if not STORE.exists():
        pytest.skip("qa-doh-hotel not built")
    db = open_store(STORE, read_only=True)
    try:
        return score_cards(db, load_truth(TRUTH, db), tz="Asia/Qatar")
    finally:
        db.close()


def test_every_planted_fault_is_scored_and_every_open_card_judged(cards: dict[str, Any]) -> None:
    faults = cards["faults"]
    assert isinstance(faults, list) and [f["id"] for f in faults] == [f"H{n}" for n in range(1, 9)]
    assert all(f["cards"] >= 1 for f in faults), "every planted fault reaches the inbox"
    opened = cards["open_cards"]
    assert isinstance(opened, list) and len(opened) == cards["open"]
    assert [c["rank"] for c in opened] == list(range(1, len(opened) + 1)), "open cards lead the inbox"
    for card in opened:
        assert card["matches"] in {None, *(f["id"] for f in faults)}
        assert card["cause_is_the_planted_one"] is False or card["matches"] is not None


def test_the_humid_cards_count_the_rooms_unsold_after_a_check_out(cards: dict[str, Any]) -> None:
    humid = cards["humid"]
    assert humid, "the humidity rule reaches the inbox"
    for card in humid:
        assert card["findings"] >= card["unsold"] >= card["after_checkout"] >= 0
    assert any(not c["shared"] and 2 * c["after_checkout"] > c["findings"] for c in humid)


def test_each_estimate_names_its_meter_or_its_fan_coils_and_the_report_says_what_is_not_metered(
    cards: dict[str, Any],
) -> None:
    estimates = cards["estimates"]
    assert isinstance(estimates, list) and estimates
    assert all(e["meter"] is None or str(e["meter"]).endswith("-M-CHW") for e in estimates)
    assert all(e["kwh"] > 0 for e in estimates)
    rooms = cards["room_estimates"]
    assert [r["id"] for r in rooms] == ["H1", "H2", "H7", "H8"]
    for room in rooms:
        assert room["carries_a_number"] == (room["rule"] in CHECKED_ROOM_RULES)
        assert (room["why_not"] is None) == room["carries_a_number"]
        if room["estimate_kwh_th"] is not None:
            assert room["low_kwh_th"] <= room["estimate_kwh_th"] <= room["high_kwh_th"]
            assert 0 < room["sized"] <= room["findings"] and room["compared"] <= room["spells"]
        if room["rule"] == "guest_room_humidity_high":
            assert room["estimate_kwh_th"] is None, "drying a room costs cooling: no saving"
    text = hotel_markdown(
        {
            "generated_by": "barid fdd hotel",
            "store": "s",
            "ground_truth": "t",
            "found": 0,
            "planted": 0,
            "units": {"room-night": "r", "equipment-day": "e"},
            "faults": [],
            "other_rules": [],
            "unbound": [],
            "cards": cards,
        }
    )
    assert "## Cards: one per cause" in text and NOT_METERED in text
    assert "an engineering estimate against the simulated truth" in text
    assert "### Humid rooms outside the planted fault" in text
