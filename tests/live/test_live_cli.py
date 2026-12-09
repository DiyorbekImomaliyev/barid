"""``barid live``: run on a working folder, a command from a second writer (F12), a slow read (F18)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from _twin import SCENE_CARD, STORE, facts, feed, fingerprint, run, write_replay
from typer.testing import CliRunner

from barid.cli import app
from barid.ingest.replay import ReplayFeed
from barid.live.applier import CommandQueue
from barid.live.cli import TIMEOUT_EXIT
from barid.live.service import LiveOptions, LiveRun
from barid.live.workspace import Workspace

COMMAND = {
    "id": "approve-scene-1",
    "kind": "approve",
    "target": SCENE_CARD,
    "role": "facility-manager",
    "at": "2026-01-09T09:05:00+03:00",
    "reason": "Lock the weekend schedule on the hall's air unit.",
}


def live(*args: str) -> Any:
    return CliRunner().invoke(app, ["live", *args], catch_exceptions=False)


def decided(space: Workspace) -> list[dict[str, Any]]:
    return [e for e in facts(space, "ledger") if e["kind"] == "decided"]


def test_live_run_on_a_working_folder_resumes_it_and_prints_the_card(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    first = live("run", "--store", STORE, "--work", str(space.root), "--replay", str(replay))
    assert first.exit_code == 0, first.output
    assert SCENE_CARD in first.output
    again = live("run", "--store", STORE, "--work", str(space.root), "--replay", str(replay))
    assert again.exit_code == 0, again.output
    assert fingerprint(space) == reference, "a second run on the same file resumes at its end"


def test_f12_a_command_while_the_live_twin_holds_the_store_is_queued_and_applied_once(
    space: Workspace, tmp_path: Path
) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    file = tmp_path / "approve.json"
    file.write_text(json.dumps(COMMAND))
    twin = LiveRun(space, ReplayFeed(write_replay(tmp_path / "none.jsonl", [])), options=LiveOptions())
    try:
        held = live("command", str(file), "--work", str(space.root))
        assert held.exit_code == 0, held.output
        assert "the live twin holds the store; queued approve-scene-1" in held.output
        assert [s.verdict for s in twin.applier.drain()] == ["applied"]
    finally:
        twin.close()
    after = live("command", str(file), "--work", str(space.root))
    assert after.exit_code == 0 and "already in the ledger" in after.output
    assert [e["subject"] for e in decided(space)] == ["D-approve-scene-1"]
    assert CommandQueue(space.commands).count("applied") == 1


def test_a_command_with_the_store_free_is_applied_directly_once(space: Workspace, tmp_path: Path) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    file = tmp_path / "approve.json"
    file.write_text(json.dumps(COMMAND))
    first = live("command", str(file), "--work", str(space.root))
    assert first.exit_code == 0 and "applied approve-scene-1" in first.output
    second = live("command", str(file), "--work", str(space.root))
    assert second.exit_code == 0 and "already in the ledger" in second.output
    assert len(decided(space)) == 1


def test_live_status_reads_live_state_and_a_stream_s_health(space: Workspace, tmp_path: Path) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    shown = live("status", "--work", str(space.root), "--stream", "P-zt")
    assert shown.exit_code == 0, shown.output
    text = " ".join(shown.output.split())
    assert '"watermark": "2026-01-09T08:00:00+03:00' in text and f'"readings": {len(feed())}' in text
    assert "fresh 5" in text, "every stream is fresh at the end of the night"
    assert '"stream": "P-zt"' in text and '"health": "fresh"' in text, "agent_stream_health answers from it"


def test_live_status_with_no_live_run_yet_is_missing_data_with_a_next_step(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["live", "status", "--work", str(tmp_path / "none")])
    assert result.exit_code == 3, result.output
    assert "no live run in" in result.output
    assert "barid live demo" in result.output


def test_f18_a_read_past_its_statement_timeout_exits_7(space: Workspace, tmp_path: Path) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    slow = live("status", "--work", str(space.root), "--timeout", "0.000001")
    assert slow.exit_code == TIMEOUT_EXIT == 7
    assert "query timed out" in slow.output
