"""The live twin's recorded run in the campus bundle: a real replay of the scene, kept byte for byte.

The Live screen plays ``live-run.json`` when no live store is served. These tests replay the scene
the way the export does and compare the result with the committed file, then read the committed
file for what the screen relies on: the frames move forward, the scene's card is posted and kept as
the inbox returns it, and nothing from the wall clock is kept.
"""

from __future__ import annotations

import itertools
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from barid.export.live import FILENAME, FORMAT, NO_RUN, live_recording, scene_for
from barid.twin.publish import LECTURE_HALL_NIGHT

REPO = Path(__file__).resolve().parents[2]
STORES = REPO / "stores"
BUNDLE = REPO / "web" / "public" / "data" / "qa-doh-campus"
RECORDING = BUNDLE / FILENAME


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    if not RECORDING.exists():
        pytest.skip("the campus bundle has no recorded run: run `make web-data`")
    return json.loads(RECORDING.read_text("utf-8"))


@pytest.mark.cli
def test_the_committed_recording_is_a_replay_of_the_scene() -> None:
    if not (STORES / f"{LECTURE_HALL_NIGHT.live_store}.rl").exists() or shutil.which("relate") is None:
        pytest.skip("needs the scene's store and the relate CLI (the live twin starts from a `relate clone`)")
    assert live_recording(LECTURE_HALL_NIGHT, STORES, REPO / "queries") == RECORDING.read_bytes(), (
        f"{FILENAME} is stale: run `make web-data`"
    )


def test_only_the_campus_twin_has_a_scene() -> None:
    assert scene_for("qa-doh-campus") is LECTURE_HALL_NIGHT
    assert scene_for("qa-doh-hotel") is None
    assert scene_for("qa-doh-portfolio") is None


def test_it_says_what_it_is(committed: dict[str, Any]) -> None:
    assert committed["format"] == FORMAT
    assert committed["simulated"] is True
    assert committed["kind"] == "recorded run of the live twin"
    assert committed["scene"]["id"] == LECTURE_HALL_NIGHT.id
    assert committed["source"] == f"replay {LECTURE_HALL_NIGHT.id}.jsonl"
    # Whose run it is, so no screen plays it under another site.
    site = {"id": committed["scene"]["site"], "name": "QA-DOH Campus", "bundle": BUNDLE.name}
    assert committed["site"] == site
    manifest = json.loads((BUNDLE / "manifest.json").read_text("utf-8"))
    assert manifest["files"]["live"] == FILENAME
    assert manifest["live_run"] == {
        "file": FILENAME,
        "site": committed["site"]["id"],
        "scene": LECTURE_HALL_NIGHT.id,
        "reason": None,
    }


def test_a_site_without_a_scene_says_its_bundle_has_no_recorded_run() -> None:
    hotel = BUNDLE.parent / "qa-doh-hotel"
    if not (hotel / "manifest.json").exists():
        pytest.skip("the hotel bundle is not exported: run `make web-data`")
    manifest = json.loads((hotel / "manifest.json").read_text("utf-8"))
    assert "live" not in manifest["files"] and not (hotel / FILENAME).exists()
    assert manifest["live_run"] == {"file": None, "site": None, "scene": None, "reason": NO_RUN}


def test_the_scene_card_carries_a_rough_estimate_from_its_units_own_meter(committed: dict[str, Any]) -> None:
    """The night is past the store's daily record, so the card is screened on LH-AHU-1's own meter
    and labelled an estimate of its own hours, not carried to a year."""
    (card,) = [c for c in committed["cards"] if c["id"] in committed["scene"]["expect"]]
    value = card["value"]
    assert value["basis"] == "estimate" and value["kwh"] is not None and value["kwh"] > 0
    assert "LH-AHU-1-M-CHW" in value["note"] and "Not carried to a year" in value["note"]
    assert not str(value["period"]).startswith("per year")


def test_the_frames_move_forward_to_every_reading(committed: dict[str, Any]) -> None:
    frames = committed["frames"]
    assert len(frames) >= 8
    for before, after in itertools.pairwise(frames):
        assert after["readings"] >= before["readings"]
        assert after["watermark"] >= before["watermark"]
        assert after["derived_to"] >= before["derived_to"]
    assert frames[0]["readings"] == 0
    assert frames[-1]["readings"] == committed["messages"]
    assert frames[-1]["derived_to"] == frames[-1]["watermark"]


def test_the_scene_s_card_is_posted_and_kept_as_the_inbox_returns_it(committed: dict[str, Any]) -> None:
    posted = [card for frame in committed["frames"] for card in frame["posted"]]
    assert len(posted) == len(set(posted))
    assert set(committed["scene"]["expect"]) <= set(posted)
    assert sorted(card["id"] for card in committed["cards"]) == sorted(posted)
    for card in committed["cards"]:
        assert {"id", "state", "title", "finding", "where", "value", "evidence"} <= set(card)
        assert card["value"]["simulated"] is True


def test_no_wall_clock_is_kept(committed: dict[str, Any]) -> None:
    assert all("committed_at" not in frame for frame in committed["frames"])
