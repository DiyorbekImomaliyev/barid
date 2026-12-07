"""The reviewed recording plan and what it needs: standing notes, the store's own time, the words a
search found, the consent block of a recording run, and the what-if tool the agent can call."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
import relate
import typer

from barid.agent import cli as agent_cli
from barid.agent import runner
from barid.agent.approvals import Approvals, FollowUp, approval_commands
from barid.agent.commands import parse
from barid.agent.horizon import store_instant
from barid.agent.recording import CAPABILITIES, load_plan, shows
from barid.agent.replay import _still_found  # pyright: ignore[reportPrivateUsage]
from barid.agent.session import ToolCall, search_view
from barid.agent.settings import SESSIONS
from barid.catalog import Catalog
from barid.consent import PaidCall

NOTE = {
    "id": "expect-x",
    "kind": "expect",
    "target": "C-ets_low_delta_t:ETS-LIB:20260614T0700",
    "role": "energy-manager",
    "at": "2026-10-20T09:00:00+03:00",
    "reason": "Cleaning booked for November.",
    "scope": "unit",
    "review_at": "2026-11-15",
    "rule_ids": ["ets_low_delta_t"],
}


def test_the_plan_shows_connection_memory_and_the_hotels_measured_fix_and_judges_unit_cards() -> None:
    plan = load_plan()
    by_id = {s.id: s for s in plan.sessions}
    assert len(plan.sessions) == 18 and plan.session_cap_usd == 0.75 and plan.total_cap_usd == 6.0
    assert "connection" in by_id["campus-connection"].shows and "search" in by_id["campus-connection"].shows
    assert by_id["campus-quiet"].card == plan.standing[0].card and "memory" in by_id["campus-quiet"].shows
    pool = by_id["hotel-pool"]
    assert (
        {"outcome", "whatif"} <= set(pool.shows) and "inconclusive" in pool.says and "simulated" in pool.says
    )
    hotel = [s for s in plan.sessions if s.site == "QA-DOH-HOTEL"]
    assert all(s.card is None or not s.card.startswith("C-guest_room") for s in hotel)
    approvals = [step for s in hotel for step in s.after if step.kind == "approve"]
    assert [a.card for a in approvals] == ["C-function_space_unbooked_cooling:HTL-AHU-BALL:20260503T0800"]


def test_a_claimed_capability_needs_the_step_and_its_digest() -> None:
    record = next(iter(sorted(SESSIONS.glob("*.json"))))
    from barid.agent.session import load_session  # noqa: PLC0415

    base = load_session(record)
    call = ToolCall(
        n=99,
        tool="mcp__relate__read_cypher",
        input={},
        decision="allow",
        reason="",
        query_id="agent_connection",
        digest="sha256:aa",
    )
    with_digest = base.model_copy(update={"tool_calls": [call]})
    without = base.model_copy(update={"tool_calls": [call.model_copy(update={"digest": None})]})
    assert shows(with_digest, "connection") and not shows(without, "connection")
    memory = call.model_copy(update={"query_id": "agent_memory_trail"})
    assert shows(base.model_copy(update={"tool_calls": [memory]}), "memory")
    assert CAPABILITIES["memory"][0] == "agent_memory_trail"


def test_a_standing_note_applies_where_its_card_is_and_nowhere_else() -> None:
    db = relate.connect(":memory:")  # no schema: the card needs only its id here
    db.execute("CREATE (:InboxItem {id: $id})", {"id": NOTE["target"]}).consume()
    standing = Approvals(
        graded_at=dt.datetime(2026, 11, 1, 9, tzinfo=dt.UTC),
        approvals=[],
        commands=[FollowUp(command=parse(NOTE))],
    )
    assert [c.id for c in approval_commands(db, standing, {}, last_day=dt.date(2026, 10, 31))] == ["expect-x"]
    assert approval_commands(db, standing, {}, last_day=dt.date(2026, 10, 19)) == []
    db.execute("MATCH (c:InboxItem) DETACH DELETE c").consume()
    assert approval_commands(db, standing, {}, last_day=dt.date(2026, 10, 31)) == []


def test_a_build_stamps_the_midnight_after_the_stores_last_day(bundle_db: relate.Connection) -> None:
    instant = store_instant(bundle_db, Catalog.load("queries"))
    assert instant is not None and instant.isoformat() == "2026-01-01T00:00:00+03:00"


class _Box:
    def __init__(self, hits: list[dict[str, Any]]) -> None:
        self.hits = hits

    def search(self, text: str, kinds: list[str] | None, limit: int) -> dict[str, Any]:
        return {"text": text, "hits": self.hits[:limit]}


def test_a_search_replays_by_the_building_things_it_found_whatever_the_ledger_adds() -> None:
    ahu = {"kind": "equipment", "id": "LIB-AHU-1", "label": "AHU", "title": "Library AHU 1", "rrf": 0.03}
    card = {"kind": "card", "id": "C-x", "label": "InboxItem", "title": "old text", "rrf": 0.02}
    seen, view = search_view([card, ahu])
    assert seen == ["equipment:LIB-AHU-1"]
    call = ToolCall(
        n=1,
        tool="mcp__barid__search",
        input={"text": "library air unit"},
        decision="allow",
        reason="",
        hits=seen,
        ledger_free_digest=view,
    )
    note = {"kind": "note", "id": "F-new", "title": "library note", "rrf": 0.05}
    rescored = {**ahu, "rrf": 0.01}
    assert _still_found(call, _Box([note, {**card, "title": "new text"}, rescored]))  # type: ignore[arg-type]
    assert not _still_found(call, _Box([note, card]))  # type: ignore[arg-type]
    assert not _still_found(call, _Box([{**ahu, "title": "renamed"}]))  # type: ignore[arg-type]


def test_the_cost_block_of_a_run_states_its_caps() -> None:
    block = PaidCall(
        model="claude-sonnet-5-5",
        sessions=18,
        max_usd=0.75,
        expected_usd=0.25,
        total_cap_usd=6.0,
        hard_max_usd=6.5,
    ).lines()
    assert (
        "maximum   $6.50 ($0.75 per session; no session starts that could pass the $6.00 total cap)"
        in block[-1]
    )
    assert "about $4.50" in block[3]


def test_a_recording_run_refuses_an_api_key_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    run = agent_cli.Run(rows=[], session_cap=0.75, total_cap=6.0, hard_maximum=6.5)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setattr(runner, "auth_status", lambda: False)
    with pytest.raises(typer.Exit) as stopped:
        agent_cli._consent(run, model="claude-sonnet-5-5", yes=True)  # pyright: ignore[reportPrivateUsage]
    assert stopped.value.exit_code == 4
    assert agent_cli._consent(run, model="claude-sonnet-5-5", yes=True, api_key=True)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setattr(runner, "auth_status", lambda: True)
    monkeypatch.setattr(runner, "_auth_status", lambda: {"loggedIn": True, "authMethod": "claude.ai"})
    assert agent_cli._consent(run, model="claude-sonnet-5-5", yes=True)  # pyright: ignore[reportPrivateUsage]


def test_the_agent_can_call_the_what_if_preview(bundle_db: relate.Connection) -> None:
    import asyncio  # noqa: PLC0415

    from mcp import Client  # noqa: PLC0415

    from barid.agent.guard import WHATIF_PREVIEW, Guard  # noqa: PLC0415
    from barid.agent.tools import Toolbox  # noqa: PLC0415

    server = runner._barid_server(Toolbox(db=bundle_db, guard=Guard(Catalog.load("queries"))))  # pyright: ignore[reportPrivateUsage]

    async def names() -> set[str]:
        async with Client(server["instance"]) as client:
            return {t.name for t in (await client.list_tools()).tools}

    assert WHATIF_PREVIEW.rsplit("__", 1)[-1] in asyncio.run(names())
