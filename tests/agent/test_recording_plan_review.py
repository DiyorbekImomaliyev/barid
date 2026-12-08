"""The reviewed recording plan and what it needs: standing notes, the store's own time, the words a
search found, the consent block of a recording run, and the what-if tool the agent can call."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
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
    assert (
        by_id["campus-quiet"].card in {s.card for s in plan.standing}
        and "memory" in by_id["campus-quiet"].shows
    )
    pool = by_id["hotel-pool"]
    assert (
        {"outcome", "whatif"} <= set(pool.shows) and "inconclusive" in pool.says and "simulated" in pool.says
    )
    hotel = [s for s in plan.sessions if s.site == "QA-DOH-HOTEL"]
    assert all(s.card is None or not s.card.startswith("C-guest_room") for s in hotel)
    approvals = [step for s in hotel for step in s.after if step.kind == "approve"]
    assert [a.card for a in approvals] == ["C-function_space_unbooked_cooling:HTL-AHU-BALL"]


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


# --- The Haiku rehearsal of 7 December: what went stale, and the checks it showed were wrong ----


def test_a_result_the_cli_cut_is_an_error_and_acceptance_names_it() -> None:
    """Five sessions went stale: the CLI saved each result over its 25,000-token limit to a file
    and handed the hooks a note, which Barid digested. A result that is not Relate's JSON is now
    recorded as an error, and acceptance names the call."""
    from barid.agent.acceptance import _call_problems  # pyright: ignore[reportPrivateUsage]  # noqa: PLC0415
    from barid.agent.guard import READ_CYPHER  # noqa: PLC0415
    from barid.agent.session import CUT_BY_CLI, MODEL_ROWS_CHARS, load_session, result_facts  # noqa: PLC0415

    assert runner.MCP_RESULT_TOKENS >= 155_000, "a hotel-wide result is up to 155,000 characters"
    assert MODEL_ROWS_CHARS < runner.MCP_RESULT_TOKENS
    note = "<persisted-output>Output too large (52.1KB). Full output saved to: x.txt</persisted-output>"
    facts = result_facts(READ_CYPHER, [{"type": "text", "text": note}])
    assert facts.error is not None and facts.error.startswith(CUT_BY_CLI)
    record = load_session(SESSIONS / "s1.json")
    call = record.tool_calls[0].model_copy(update={"error": facts.error})
    cut = record.model_copy(update={"tool_calls": [call, *record.tool_calls[1:]]})
    assert any("cut by the CLI" in p for p in _call_problems(cut))
    assert not any("cut by the CLI" in p for p in _call_problems(record))


def test_the_runner_lifts_the_clis_limit_on_one_result(bundle: Path, bundle_db: relate.Connection) -> None:
    from barid.agent.guard import Guard  # noqa: PLC0415
    from barid.agent.settings import AgentSettings  # noqa: PLC0415
    from barid.agent.tools import Toolbox  # noqa: PLC0415

    guard = Guard(Catalog.load("queries"))
    options = runner.build_options(
        bundle, AgentSettings(), runner.Recorder(guard, None), Toolbox(db=bundle_db, guard=guard), system=""
    )
    assert options.env["MAX_MCP_OUTPUT_TOKENS"] == str(runner.MCP_RESULT_TOKENS)


def test_the_enhanced_schema_replays_by_the_twins_values_and_the_example_ids() -> None:
    """hotel-explore went stale on the build's copy: a card's state and an intervention's status
    had gained values there. Those, and an example's text, are left out of what replay compares."""
    from barid.agent.guard import ENHANCED_SCHEMA  # noqa: PLC0415
    from barid.agent.session import ResultFacts, result_facts  # noqa: PLC0415

    def facts(states: list[str], statuses: list[str], statement: str, risers: list[str]) -> ResultFacts:
        data = {
            "values": [
                {"label": "InboxItem", "property": "state", "values": states},
                {"label": "Intervention", "property": "status", "values": statuses},
                {"label": "FCU", "property": "riser", "values": risers},
            ],
            "examples": [{"id": "agent_equipment", "title": "t", "similarity": 0.3, "statement": statement}],
        }
        return result_facts(ENHANCED_SCHEMA, [{"type": "text", "text": json.dumps(data)}])

    recorded = facts(["new"], ["approved"], "MATCH (n) RETURN n LIMIT 1", ["HTL-RISER-E"])
    grown = facts(
        ["approved", "new"], ["approved", "proposed"], "MATCH (m) RETURN m LIMIT 1", ["HTL-RISER-E"]
    )
    moved = facts(["new"], ["approved"], "MATCH (n) RETURN n LIMIT 1", ["HTL-RISER-W"])
    assert recorded.digest != grown.digest and recorded.ledger_free_digest == grown.ledger_free_digest
    assert recorded.ledger_free_digest != moved.ledger_free_digest


def test_explore_counts_a_vetted_statement_and_a_repair_includes_one_relate_refused() -> None:
    from barid.agent.recording import repaired  # noqa: PLC0415
    from barid.agent.session import load_session  # noqa: PLC0415

    base = load_session(SESSIONS / "s1.json")
    ran = ToolCall(
        n=2, tool="mcp__relate__read_cypher", input={}, decision="allow", reason="", explore=True, digest="d"
    )
    refused = ran.model_copy(update={"n": 1, "digest": None, "error": "SafeModeViolation: no LIMIT"})
    assert shows(base.model_copy(update={"tool_calls": [ran]}), "explore")
    assert not repaired(base.model_copy(update={"tool_calls": [ran]}))
    assert repaired(base.model_copy(update={"tool_calls": [refused, ran]}))
    blast = ran.model_copy(update={"explore": False, "query_id": "fdd_blast_radius"})
    assert shows(base.model_copy(update={"tool_calls": [blast]}), "affected")


def test_a_card_reference_names_the_latest_card_of_its_rule_on_its_unit() -> None:
    from barid.agent.approvals import resolve_card  # noqa: PLC0415

    db = relate.connect(":memory:")
    for card, opened in (("C-r:U1:20250101T0000", "2025-01-01"), ("C-r:U1:20260101T0000", "2026-01-01")):
        db.execute(
            "CREATE (:InboxItem {id: $id, opened_at: date($at)})", {"id": card, "at": opened}
        ).consume()
    assert resolve_card(db, "C-r:U1") == "C-r:U1:20260101T0000"
    assert resolve_card(db, "C-r:U1:20250101T0000") == "C-r:U1:20250101T0000"
    assert resolve_card(db, "C-r:U2") is None
    assert resolve_card(db, "C-r:U") is None


def test_the_judgments_check_asks_what_a_judge_needs(bundle: Path, tmp_path: Path) -> None:
    """A finding about something no card shows explains no card, and that is no fault; where people
    act on the planned card, a judgment of the session must explain it."""
    import shutil  # noqa: PLC0415

    from barid.agent.acceptance import check_judgments  # noqa: PLC0415
    from barid.agent.inbox import build_cards  # noqa: PLC0415
    from barid.agent.ledger import write_judgments  # noqa: PLC0415
    from barid.agent.session import load_session  # noqa: PLC0415

    planned = {s.id: s for s in load_plan().sessions}["flagship"]
    flagship = load_session(SESSIONS / "flagship.json")
    copy = tmp_path / "snapshot.rl"  # the store as the rebuild after the recording leaves it
    shutil.copyfile(bundle, copy)
    bundle_db = relate.connect(str(copy))
    catalog = Catalog.load("queries")
    write_judgments(bundle_db, flagship)
    build_cards(bundle_db, catalog, at=store_instant(bundle_db, catalog))
    problems, notes = check_judgments(flagship, bundle_db, planned)
    assert problems == [] and "cards explained by the session's" in notes[0]
    assert check_judgments(flagship, bundle_db, None)[0] == []
    other = "C-zone_too_cold:ENG-L1-Z2"  # a 2026 card: the end-2025 snapshot cannot hold it
    step = planned.after[0].model_copy(update={"card": other})
    elsewhere = planned.model_copy(update={"card": other, "after": [step]})
    problems, _ = check_judgments(flagship, bundle_db, elsewhere)
    # Acted on, the card must exist after the rebuild and a judgment of the session must explain it.
    assert len(problems) == 1, problems
    assert "no judgment of the session explains it" in problems[0] or "is not in the store" in problems[0]


def test_replay_leaves_out_only_the_notes_people_gave_after_the_recorded_answers() -> None:
    """s2 and s5 read the notes in force; s5's own follow-ups (an expectation and a confirmation)
    are in the store now. Replay leaves out exactly those notes, never a standing one or a change."""
    from barid.agent.digest import rows_digest  # noqa: PLC0415
    from barid.agent.replay import follow_up_notes, without_later_notes  # noqa: PLC0415

    later = follow_up_notes()
    assert "F-expect-adm-saturday-registration" in later
    assert "F-expect-ets-lib-cleaning" not in later, "a standing note was there when the session ran"
    columns = ["card", "feedback", "kind"]
    seen = [{"card": "C-x", "feedback": "F-expect-ets-lib-cleaning", "kind": "expected"}]
    call = ToolCall(
        n=1,
        tool="mcp__relate__read_cypher",
        input={},
        decision="allow",
        reason="",
        query_id="agent_feedback_in_force",
        digest=rows_digest(columns, seen),
    )

    def content(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        return [{"type": "text", "text": json.dumps({"columns": columns, "rows": rows})}]

    follow = {"card": "C-y", "feedback": "F-expect-adm-saturday-registration", "kind": "expected"}
    assert without_later_notes(content([*seen, follow]), call, later) == 1
    standing = {"card": "C-z", "feedback": "F-other-standing", "kind": "note"}
    assert without_later_notes(content([*seen, standing]), call, later) is None
    changed = [{**seen[0], "kind": "false_alarm"}, follow]
    assert without_later_notes(content(changed), call, later) is None


def test_a_date_the_store_holds_for_a_note_is_not_a_late_date() -> None:
    """campus-quiet quotes the review date of the note it reads (15 November 2026, after the
    store's last day): the store holds that date, so it is no claim from the future."""
    from barid.agent.acceptance import _late_dates, _note_dates  # pyright: ignore[reportPrivateUsage]  # noqa: PLC0415
    from barid.agent.session import load_session  # noqa: PLC0415
    from barid.agent.settings import CAMPUS_STORES  # noqa: PLC0415

    store = CAMPUS_STORES[1]
    if not store.exists():
        pytest.skip("campus store not built")
    db = relate.connect(str(store), read_only=True)
    try:
        held = _note_dates(db)
    finally:
        db.close()
    assert dt.date(2026, 11, 15) in held
    record = load_session(SESSIONS / "s1.json")
    named = record.model_copy(
        update={
            "diagnosis": record.diagnosis.model_copy(
                update={"summary": "Quiet until its review on 2026-11-15, then back by 2026-12-24."}
            )
        }
    )
    assert _late_dates(named, dt.date(2026, 10, 31), held) == ["2026-12-24"]
    assert _late_dates(named, dt.date(2026, 10, 31)) == ["2026-11-15", "2026-12-24"]
