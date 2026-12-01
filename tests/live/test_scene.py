"""Rules on arrival: the weekend night becomes a finding and its card as the windows close."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from _twin import SCENE_CARD, SCENE_FINDING, facts, feed, run, write_replay

from barid.live.workspace import Workspace


def test_the_weekend_night_posts_its_card_as_soon_as_its_window_closes(
    space: Workspace, tmp_path: Path
) -> None:
    summary = run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    posted = {c.card: c for c in summary.cards}
    assert SCENE_CARD in posted
    card = posted[SCENE_CARD]
    assert card.finding == SCENE_FINDING
    assert card.first_seen == "2026-01-09T01:00:00+03:00"
    assert card.latency_s is not None and card.latency_s < 30
    cards = {row["id"]: row for row in facts(space, "cards")}
    assert cards[SCENE_CARD]["finding"] == SCENE_FINDING


def test_the_reference_run_is_what_the_scene_should_leave(reference: dict[str, Any]) -> None:
    assert SCENE_FINDING in {f["id"] for f in reference["findings"]}
    assert len(reference["readings"]) == 32 * 5
    (live,) = reference["live"]
    assert live["readings"] == 32 * 5 and live["rejects"] == 0 and live["late"] == 0
    assert live["watermark"].startswith("2026-01-09T08:00")
