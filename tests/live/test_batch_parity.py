"""The live twin and the batch agree: same rule code, same card builder, same answer.

After a live night, ``barid fdd run`` over the series the live twin wrote (the committed Parquet
plus its segments), followed by the card builder, on a fresh copy of the committed store, finds
the same faults and posts the same cards.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pandas as pd
from _twin import LIVE, SCENE_CARD, TZ, facts, feed, local, run, workspace, write_replay
from typer.testing import CliRunner

from barid.agent.build import record_chain
from barid.agent.inbox import build_cards
from barid.agent.settings import QUERIES
from barid.catalog import Catalog
from barid.cli import app
from barid.fdd.series import source_for
from barid.live.series import LiveSeries
from barid.live.workspace import Workspace
from barid.schema import stamp_labels
from barid.store import open_store

END = local("2026-01-09T08:00")


def _findings(space: Workspace) -> list[tuple[Any, ...]]:
    return [
        (
            f["id"],
            f["rule"],
            f["status"],
            f["first_seen"],
            f["last_seen"],
            round(float(f["severity"] or 0), 6),
        )
        for f in facts(space, "findings")
    ]


def test_the_batch_over_the_live_series_finds_the_same_faults_and_posts_the_same_cards(
    committed: Path, space: Workspace, tmp_path: Path
) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    batch = workspace(committed, tmp_path / "batch")
    shutil.rmtree(batch.series)
    shutil.copytree(space.series, batch.series)
    result = CliRunner().invoke(
        app, ["fdd", "run", "--store", str(batch.store), "--series", str(batch.series), "--tz", TZ]
    )
    assert result.exit_code == 0, result.output
    db = open_store(batch.store)
    try:
        stamp_labels(db)
        catalog = Catalog.load(QUERIES)
        build_cards(db, catalog, at=END)
        record_chain(db, catalog, approvals=None)
    finally:
        db.close()
    assert _findings(batch) == _findings(space)
    live_cards = [(c["id"], c["finding"], c["title"], c["summary"]) for c in facts(space, "cards")]
    batch_cards = [(c["id"], c["finding"], c["title"], c["summary"]) for c in facts(batch, "cards")]
    assert batch_cards == live_cards and SCENE_CARD in {c[0] for c in live_cards}


def test_the_live_series_hands_the_rules_what_a_parquet_source_over_the_folder_gives(
    committed: Path, space: Workspace, tmp_path: Path
) -> None:
    """Held in memory and appended segment by segment, it equals reading the whole folder again."""
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    held = LiveSeries(workspace(committed, tmp_path / "before").series, tz=TZ)
    for segment in sorted(space.segments.glob("*.parquet")):
        held.append(pd.read_parquet(segment))
    frame = held.source(END).frame
    streams = [str(c) for c in frame.columns]
    read = source_for(space.series, tz=TZ).load(streams)
    expected = read[read.index < END][streams]
    pd.testing.assert_frame_equal(frame[streams], expected, check_freq=False, check_names=False)
    assert frame.index.min() < LIVE[0] < frame.index.max()
