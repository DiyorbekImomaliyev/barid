"""The 2:07 a.m. scene on the real campus store: published, ingested, carded and exported.

It needs the committed ``qa-doh-campus-2025`` bundle with its series and the relate CLI (the live
copy is made with ``relate clone``), so it is skipped where those are absent. The committed bundle
is only read: its hash is the same before and after.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from barid.cli import app
from barid.live.workspace import sha256
from barid.paths import repo_root
from barid.twin.publish import LECTURE_HALL_NIGHT

pytestmark = pytest.mark.cli

STORES = repo_root() / "stores"
BUNDLE = STORES / f"{LECTURE_HALL_NIGHT.live_store}.rl"
CARD = "C-ahu_cooling_on_weekend:LH-AHU-1:20260102T0100"


@pytest.mark.skipif(
    not BUNDLE.exists() or not (STORES / "timeseries" / LECTURE_HALL_NIGHT.store).is_dir(),
    reason="the campus bundle and its series are not built",
)
def test_the_lecture_hall_night_posts_its_card_and_the_bundle_holds_it(tmp_path: Path) -> None:
    before = sha256(BUNDLE)
    replay = tmp_path / "night.jsonl"
    runner = CliRunner()
    published = runner.invoke(app, ["live", "publish", "--replay", str(replay)], catch_exceptions=False)
    assert published.exit_code == 0, published.output
    assert "published" in published.output and replay.stat().st_size > 0
    work, bundle = tmp_path / "work", tmp_path / "bundle"
    args = ["--work", str(work), "--fresh", "--replay", str(replay), "--export", str(bundle)]
    ran = runner.invoke(app, ["live", "run", *args], catch_exceptions=False)
    assert ran.exit_code == 0, ran.output
    text = " ".join(ran.output.split())
    found = re.search(
        rf"card {re.escape(CARD)} \(first seen [^)]+\), ([0-9.]+) s after its first message", text
    )
    assert found is not None, ran.output
    assert float(found.group(1)) < 120.0
    assert CARD in text.split("cards of this run in it:")[1], "the card is in the exported bundle"
    assert sha256(BUNDLE) == before, "the committed store is never opened read-write"
