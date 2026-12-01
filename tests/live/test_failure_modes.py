"""F1-F14 on the tiny twin: however the readings arrive, the store ends as the reference run left it.

The reference run delivers the feed once, in order (``conftest.reference``). Each test delivers it
another way (twice, shuffled, a reading late, a crash in the middle) and compares fingerprints
(``_twin.fingerprint``), or says exactly which part may differ and why.
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path
from typing import Any

import pytest
from _twin import (
    HOUR,
    LIVE,
    SCENE_CARD,
    SITE,
    TZ,
    facts,
    feed,
    fingerprint,
    fuzz,
    local,
    payload,
    run,
    workspace,
    write_replay,
)

import barid.live.rules as live_rules
from barid import obs
from barid.ingest.replay import ReplayFeed
from barid.ingest.segments import Segments
from barid.ingest.wire import reading_topic
from barid.live import service
from barid.live.applier import CommandQueue
from barid.live.rules import UNKNOWN_RULE
from barid.live.service import LiveRun
from barid.live.workspace import Workspace
from barid.store import open_store


class CrashError(Exception):
    """A process dying at this point: nothing after it runs, the store is closed as it stands."""


def resume_after(space: Workspace, replay: Path) -> int | None:
    return Segments(space.segments, tz=TZ).position(f"replay {replay.name}")


def counter(space: Workspace, name: str) -> int:
    db = open_store(space.store, read_only=True)
    try:
        return int(db.execute(f"MATCH (l:LiveState) RETURN l.{name} AS n").fetchall()[0]["n"])
    finally:
        db.close()


def hour_of(message: dict[str, Any]) -> str:
    return str(message["ts"])[:13]


def delayed(messages: list[dict[str, Any]], stream: str, at: str, until: str) -> list[dict[str, Any]]:
    """``messages`` with ``stream``'s reading at ``at`` moved after the last message of hour ``until``."""
    held = next(m for m in messages if m["stream"] == stream and hour_of(m) == at)
    rest = [m for m in messages if m is not held]
    cut = max(i for i, m in enumerate(rest) if hour_of(m) == until) + 1
    return [*rest[:cut], held, *rest[cut:]]


def test_f1_every_message_delivered_twice_leaves_the_fingerprint_of_once(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    messages = [m for m in feed() for _ in range(2)]
    summary = run(space, write_replay(tmp_path / "twice.jsonl", messages))
    assert fingerprint(space) == reference
    assert summary.duplicates == len(feed()) == counter(space, "duplicates")


def test_f2_readings_shuffled_within_the_hold_leave_the_fingerprint_of_in_order(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    rng = random.Random(7)  # noqa: S311
    in_order = feed()
    jitter = {id(m): rng.uniform(0.0, 1.5) * HOUR for m in in_order}
    messages = sorted(in_order, key=lambda m: dt.datetime.fromisoformat(m["ts"]) + jitter[id(m)])
    assert [hour_of(m) for m in messages] != [hour_of(m) for m in in_order], "the shuffle crosses hours"
    summary = run(space, write_replay(tmp_path / "shuffled.jsonl", messages))
    assert fingerprint(space) == reference
    assert summary.revisions == 0 and summary.rejects == 0


def test_f3_a_reading_late_within_two_hours_reopens_its_window_once_and_ends_the_same(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    """zt's 10:00 reading lands after 12:00's: its window had closed, so it reopens and is derived again."""
    messages = delayed(feed(), "zt", "2026-01-08T10", until="2026-01-08T12")
    with obs.capture() as seen:
        summary = run(space, write_replay(tmp_path / "late.jsonl", messages))
    assert fingerprint(space) == reference
    assert summary.revisions == 1 and summary.late == 0
    (revised,) = seen.named("window.revised")
    assert revised["window"].startswith("2026-01-08T10:00") and revised["stream"] == "zt"
    assert counter(space, "revisions") == 1


def test_f4_a_reading_later_than_two_hours_goes_to_late_and_leaves_the_graph_as_without_it(
    committed: Path, space: Workspace, tmp_path: Path
) -> None:
    messages = delayed(feed(), "zt", "2026-01-08T10", until="2026-01-08T14")
    summary = run(space, write_replay(tmp_path / "very-late.jsonl", messages))
    assert summary.late == 1 and summary.revisions == 0
    without = workspace(committed, tmp_path / "without")
    never = [m for m in feed() if not (m["stream"] == "zt" and hour_of(m) == "2026-01-08T10")]
    run(without, write_replay(tmp_path / "without.jsonl", never))
    leave = ("late", "health.late", "live.late")
    assert fingerprint(space, leave_out=leave) == fingerprint(without, leave_out=leave)
    (letter,) = fingerprint(space)["late"]
    assert "beyond the lateness allowed" in letter[0] and '"stream":"zt"' in letter[1]
    zt = next(h for h in facts(space, "health") if h["id"] == "P-zt")
    assert zt["late"] == 1
    assert next(r for r in facts(space, "live"))["late"] == 1


def test_f5_fuzzed_messages_go_to_rejects_with_a_reason_and_the_run_ends_as_without_them(
    space: Workspace, tmp_path: Path, reference: dict[str, Any]
) -> None:
    rng = random.Random(11)  # noqa: S311
    noise = fuzz(rng, LIVE[0] - HOUR)
    messages: list[Any] = list(feed())
    for topic, raw in noise:
        messages.insert(rng.randrange(1, len(messages)), (topic, raw))
    summary = run(space, write_replay(tmp_path / "fuzzed.jsonl", messages))
    assert summary.rejects + summary.duplicates == len(noise)
    letters = fingerprint(space)["rejects"]
    assert len(letters) == summary.rejects > 300
    assert all(reason.strip() for reason, _ in letters)
    leave = ("rejects", "health.rejects", "health.since", "live.rejects")
    assert fingerprint(space, leave_out=leave) == _without(reference, leave)


def _without(found: dict[str, Any], leave: tuple[str, ...]) -> dict[str, Any]:
    out = dict(found)
    for name in leave:
        section, _, field = name.partition(".")
        if field:
            out[section] = [{k: v for k, v in row.items() if k != field} for row in out[section]]
        else:
            out.pop(section)
    return out


def test_f6_an_unknown_stream_raises_one_card_not_one_per_reading(space: Workspace, tmp_path: Path) -> None:
    messages: list[Any] = []
    for message in feed():
        messages.append(message)
        if message["stream"] == "zt":
            ghost = payload("ghost", dt.datetime.fromisoformat(message["ts"]), value=3.0)
            messages.append((reading_topic(SITE, "ghost"), json.dumps(ghost).encode()))
    with obs.capture() as seen:
        summary = run(space, write_replay(tmp_path / "ghost.jsonl", messages))
    assert summary.rejects == 32
    assert len(seen.named("ingest.unknown_stream")) == 1
    unknown = [f for f in facts(space, "findings") if f["rule"] == UNKNOWN_RULE]
    assert [f["id"] for f in unknown] == [f"{UNKNOWN_RULE}:ghost"]
    assert unknown[0]["first_seen"].startswith("2026-01-08T00:00")
    assert unknown[0]["last_seen"].startswith("2026-01-09T07:00")
    cards = [c for c in facts(space, "cards") if c["finding"] == f"{UNKNOWN_RULE}:ghost"]
    assert len(cards) == 1 and "no point or meter carries" in cards[0]["title"]
    assert SCENE_CARD in {c["id"] for c in facts(space, "cards")}
    assert sum("unknown stream ghost" in reason for reason, _ in fingerprint(space)["rejects"]) == 32


def test_f7_a_stream_that_stops_turns_silent_and_gets_an_open_data_gap(
    space: Workspace, tmp_path: Path
) -> None:
    messages = [m for m in feed() if not (m["stream"] == "zt" and m["ts"] >= "2026-01-08T10:00")]
    run(space, write_replay(tmp_path / "silent.jsonl", messages))
    zt = next(h for h in facts(space, "health") if h["id"] == "P-zt")
    assert zt["health"] == "silent" and zt["since"].startswith("2026-01-08T10:00")
    assert zt["last_ts"].startswith("2026-01-08T09:00")
    gaps = [f for f in facts(space, "findings") if "DataGap" in f["labels"]]
    assert (
        len(gaps) == 1
        and gaps[0]["status"] == "open"
        and gaps[0]["first_seen"].startswith("2026-01-08T10:00")
    )
    assert gaps[0]["id"] in {c["finding"] for c in facts(space, "cards")}, "the gap has its card"
    assert all(f["status"] != "resolved" for f in facts(space, "findings")), "nothing clears on missing data"


def _crash_on(
    monkeypatch: pytest.MonkeyPatch, owner: Any, name: str, *, call: int, caller: str | None = None
) -> None:
    """Make ``owner.name`` raise :class:`CrashError` on its ``call``-th call (from ``caller`` only)."""
    original = getattr(owner, name)
    seen = {"n": 0}

    def crashing(*args: Any, **kwargs: Any) -> Any:
        if caller is None or sys._getframe(1).f_code.co_name == caller:
            seen["n"] += 1
            if seen["n"] == call:
                raise CrashError
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, crashing)


def test_f10_a_crash_after_the_segment_before_the_commit_is_derived_again_from_the_watermark(
    space: Workspace, tmp_path: Path, reference: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    _crash_on(monkeypatch, LiveRun, "_commit", call=10, caller="_flush")
    with pytest.raises(CrashError):
        run(space, replay)
    monkeypatch.undo()
    assert len(Segments(space.segments, tz=TZ).read()) == 10 * 5, "the tenth flush is durable"
    assert counter(space, "readings") == 9 * 5, "and the graph stands at the ninth"
    summary = run(space, replay, after=resume_after(space, replay))
    assert fingerprint(space) == reference
    assert summary.duplicates == 0, "the restart resumed after the durable segment"


def test_f11_a_crash_inside_the_commit_transaction_rolls_back_and_is_derived_again(
    space: Workspace, tmp_path: Path, reference: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    original_flush, original_write = LiveRun._flush, service.write_live_state
    flushes = {"n": 0}

    def counting_flush(self: LiveRun, deliveries: Any) -> None:
        flushes["n"] += 1
        original_flush(self, deliveries)

    def crashing_write(*args: Any, **kwargs: Any) -> None:
        if flushes["n"] == 10:
            raise CrashError
        original_write(*args, **kwargs)

    monkeypatch.setattr(LiveRun, "_flush", counting_flush)
    monkeypatch.setattr(service, "write_live_state", crashing_write)
    with pytest.raises(CrashError):
        run(space, replay)
    monkeypatch.undo()
    sat = next(h for h in facts(space, "health") if h["id"] == "P-sat")
    assert sat["last_ts"].startswith("2026-01-08T08:00"), (
        "stream health written in the failed transaction is gone"
    )
    assert counter(space, "readings") == 9 * 5
    run(space, replay, after=resume_after(space, replay))
    assert fingerprint(space) == reference


def test_f11_a_crash_inside_the_derive_before_the_ledger_is_derived_again(
    space: Workspace, tmp_path: Path, reference: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    _crash_on(monkeypatch, live_rules, "record_chain", call=1)
    with pytest.raises(CrashError):
        run(space, replay)
    monkeypatch.undo()
    assert SCENE_CARD in {c["id"] for c in facts(space, "cards")}
    assert SCENE_CARD not in {e["subject"] for e in facts(space, "ledger")}
    run(space, replay, after=resume_after(space, replay))
    assert fingerprint(space) == reference


def test_a_stopped_run_resumes_from_its_durable_position_without_duplicates(
    space: Workspace, tmp_path: Path, reference: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    replay = write_replay(tmp_path / "feed.jsonl", feed())
    original = LiveRun._flush
    flushes = {"n": 0}

    def flush_then_stop(self: LiveRun, deliveries: Any) -> None:
        original(self, deliveries)
        flushes["n"] += 1
        if flushes["n"] == 12:
            self.stop()

    monkeypatch.setattr(LiveRun, "_flush", flush_then_stop)
    first = run(space, replay)
    monkeypatch.undo()
    assert first.readings == 12 * 5
    second = run(space, replay, after=resume_after(space, replay))
    assert fingerprint(space) == reference
    assert second.duplicates == 0 and counter(space, "duplicates") == 0


def _dismiss(command_id: str = "dismiss-scene-1") -> dict[str, Any]:
    return {
        "id": command_id,
        "kind": "dismiss",
        "target": SCENE_CARD,
        "role": "facility-manager",
        "at": "2026-01-09T09:00:00+03:00",
        "reason_code": "expected_use",
        "reason": "A weekend event was booked in the hall.",
    }


def _ledger_count(space: Workspace, subject: str) -> int:
    return sum(1 for e in facts(space, "ledger") if e["subject"] == subject)


def test_f13_a_command_queued_twice_is_applied_once(space: Workspace, tmp_path: Path) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    queue = CommandQueue(space.commands)
    queue.enqueue(_dismiss())
    queue.enqueue(_dismiss())
    live = LiveRun(
        space, ReplayFeed(write_replay(tmp_path / "none.jsonl", [])), options=service.LiveOptions()
    )
    try:
        settled = live.applier.drain()
    finally:
        live.close()
    assert [s.verdict for s in settled] == ["applied", "already"]
    assert _ledger_count(space, "D-dismiss-scene-1") == 1
    assert [d["id"] for d in facts(space, "decisions")] == ["D-dismiss-scene-1"]
    assert queue.count("applied") == 2 and queue.pending() == []


def test_f13_the_same_id_with_other_content_is_refused(space: Workspace, tmp_path: Path) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    queue = CommandQueue(space.commands)
    queue.enqueue(_dismiss())
    queue.enqueue(_dismiss() | {"reason_code": "wrong"})
    live = LiveRun(
        space, ReplayFeed(write_replay(tmp_path / "none.jsonl", [])), options=service.LiveOptions()
    )
    try:
        settled = live.applier.drain()
    finally:
        live.close()
    assert [s.verdict for s in settled] == ["applied", "refused"]
    assert _ledger_count(space, "D-dismiss-scene-1") == 1 and queue.count("refused") == 1


def test_f14_a_follower_that_lags_or_restarts_catches_up_from_the_store(
    space: Workspace, tmp_path: Path
) -> None:
    follower = open_store(space.store, read_only=True)
    try:
        run(space, write_replay(tmp_path / "feed.jsonl", feed()))
        lagging = follower.execute(
            "MATCH (c:InboxItem {id: $id}) RETURN c.id AS id", {"id": SCENE_CARD}
        ).fetchall()
        assert lagging == [], "an open follower reads the snapshot it opened on"
    finally:
        follower.close()
    follower = open_store(space.store, read_only=True)
    try:
        rows = follower.execute(
            "MATCH (c:InboxItem {id: $id}) MATCH (l:LiveState) RETURN c.id AS id, toString(l.watermark) AS w",
            {"id": SCENE_CARD},
        ).fetchall()
    finally:
        follower.close()
    assert [(r["id"], r["w"][:16]) for r in rows] == [(SCENE_CARD, "2026-01-09T08:00")]


def test_the_feed_ends_with_every_window_closed_and_derived(space: Workspace, tmp_path: Path) -> None:
    summary = run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    assert summary.watermark is not None and summary.watermark.startswith("2026-01-09T08:00")
    assert summary.derived_to == summary.watermark
    assert local("2026-01-09T08:00") - LIVE[0] == 32 * HOUR
