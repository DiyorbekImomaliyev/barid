"""Every card's range on both sites: it holds its figure and is never narrower than the figure's rounding.

A card shows its kWh as a whole number and its range as two more ("9,943 kWh a year, range 9,939 to
9,943"). A range that only restates the figure claims a precision no estimate here has, so the
inbox drops a range narrower than 1 % of its figure and says why (:func:`shown_range`). The
fixtures are the inboxes the committed stores hold (``test_contract.py`` and
``test_inbox_hotel.py`` write them), so these checks cover every card a person can open.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from barid.agent.inbox import MIN_RANGE_SHARE, _Value, shown_range

FIXTURES = Path(__file__).parent / "fixtures"


def _cards(site: str) -> list[dict[str, Any]]:
    data = json.loads((FIXTURES / f"inbox_{site}.json").read_text(encoding="utf-8"))
    return [card for card in data["cards"] if card["value"]["kwh"] is not None]


@pytest.mark.parametrize("site", ["campus", "hotel"])
def test_every_range_holds_its_figure_and_is_wider_than_its_rounding(site: str) -> None:
    cards = _cards(site)
    assert cards, f"the {site} inbox has no card with a kWh figure"
    for card in cards:
        value = card["value"]
        low, kwh, high = value["low"], value["kwh"], value["high"]
        assert (low is None) == (high is None), card["id"]
        if low is None:
            continue
        assert low <= kwh <= high, f"{card['id']}: {low} <= {kwh} <= {high}"
        assert round(high) - round(low) >= 1, f"{card['id']}: the range {low} to {high} rounds to one number"
        assert high - low >= MIN_RANGE_SHARE * abs(kwh), f"{card['id']}: a range under 1 % of {kwh}"


@pytest.mark.parametrize("site", ["campus", "hotel"])
def test_a_card_without_a_range_says_why(site: str) -> None:
    for card in _cards(site):
        value = card["value"]
        if value["low"] is None and value["basis"] == "estimate":
            assert "range" in (value["note"] or "").lower(), card["id"]


def test_a_range_that_restates_its_figure_is_dropped_with_a_reason() -> None:
    flat = _Value(
        what="saving", basis="estimate", kwh=35_558.8, low=35_557.2, high=35_560.8, note="Estimated."
    )
    shown = shown_range(flat)
    assert shown.low is None and shown.high is None and shown.kwh == flat.kwh
    assert shown.note is not None and shown.note.startswith("Estimated. No range is shown")


def test_a_real_range_is_kept_and_a_value_without_one_is_left_alone() -> None:
    wide = _Value(what="saving", basis="estimate", kwh=112.2, low=80.3, high=144.3, note="Estimated.")
    assert shown_range(wide) == wide
    bare = _Value(what="saving", basis="estimate", kwh=3.1)
    assert shown_range(bare) == bare
    tiny = _Value(what="saving", basis="estimate", kwh=3.1, low=2.6, high=3.4)
    assert shown_range(tiny).low is None, "under 1 kWh wide rounds to one number"
