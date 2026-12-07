"""On the live path, decisions are written only by ``agent/commands.py`` and cards only by the card builder.

Every statement the live twin sends to its store is watched. A statement that writes a Decision, a
piece of Feedback or an Intervention must come from ``barid.agent.commands``, called by the queue
consumer ``barid.live.applier``; one that writes an InboxItem must come from the card builder
(``barid.agent.inbox``), called by ``barid.live.rules`` with the batch's own code. A Notice is
neither: it records that the facility team was told about a card and decides nothing, and only
``barid.live.notices`` writes one.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate.connection
from _twin import SCENE_CARD, feed, run, write_replay

from barid.live.applier import CommandQueue
from barid.live.workspace import Workspace

_WRITE = re.compile(r"\b(MERGE|CREATE|SET|DELETE|REMOVE)\b")
_DECISION = re.compile(r"\b(MERGE|CREATE)\s*\(\s*\w*\s*:\s*(Decision|Feedback|Intervention)\b")
"""A statement that creates or merges one of those nodes. The ledger's append names Feedback only to
link a note to the event that records it, which writes no note."""
_CARD = re.compile(r":InboxItem\b")
_NOTICE = re.compile(r":Notice\b")


def _callers() -> tuple[str, ...]:
    """The ``barid`` modules on the stack, innermost first."""
    frame, out = sys._getframe(2), []
    while frame is not None:
        name = str(frame.f_globals.get("__name__", ""))
        if name.startswith("barid.") and (not out or out[-1] != name):
            out.append(name)
        frame = frame.f_back
    return tuple(out)


@pytest.fixture
def writes(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, tuple[str, ...]]]]:
    """Each statement that writes a decision, a card or a notice, with the modules that sent it."""
    seen: list[tuple[str, tuple[str, ...]]] = []
    original = relate.connection.Connection.execute

    def watched(self: relate.connection.Connection, query: str, *args: Any, **kwargs: Any) -> Any:
        if isinstance(query, str) and _WRITE.search(query):
            if _DECISION.search(query):
                seen.append(("decision", _callers()))
            elif _CARD.search(query) and re.search(r"(MERGE|CREATE)\s*\(\w*:InboxItem", query):
                seen.append(("card", _callers()))
            elif _NOTICE.search(query):
                seen.append(("notice", _callers()))
        return original(self, query, *args, **kwargs)

    monkeypatch.setattr(relate.connection.Connection, "execute", watched)
    yield seen


def _live_module(callers: tuple[str, ...]) -> str:
    return next(name for name in callers if name.startswith("barid.live."))


def test_only_commands_write_decisions_and_only_the_card_builder_writes_cards(
    space: Workspace, tmp_path: Path, writes: list[tuple[str, tuple[str, ...]]]
) -> None:
    run(space, write_replay(tmp_path / "feed.jsonl", feed()))
    queue = CommandQueue(space.commands)
    at = "2026-01-09T09:00:00+03:00"
    queue.enqueue(
        {"id": "approve-1", "kind": "approve", "target": SCENE_CARD, "role": "facility-manager", "at": at}
    )
    queue.enqueue(
        {"id": "note-1", "kind": "note", "target": SCENE_CARD, "role": "technician", "at": at}
        | {
            "reason": "The hall was empty; the unit ran all night.",
            "scope": "unit",
            "review_at": "2026-02-01",
        }
    )
    run(space, write_replay(tmp_path / "none.jsonl", []))
    assert queue.count("applied") == 2, [p.read_text() for p in sorted(queue.refused_dir.glob("*"))]
    kinds = {kind for kind, _ in writes}
    assert kinds == {"decision", "card", "notice"}, "the run wrote all three, so no check below is empty"
    for kind, callers in writes:
        if kind == "decision":
            assert "barid.agent.commands" in callers and _live_module(callers) == "barid.live.applier", (
                callers
            )
        elif kind == "card":
            assert "barid.agent.inbox" in callers and _live_module(callers) == "barid.live.rules", callers
        else:
            assert _live_module(callers) == "barid.live.notices", callers
            assert "barid.agent.commands" not in callers and "barid.agent.inbox" not in callers, callers
