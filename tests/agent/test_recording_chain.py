"""The recording chain end to end, driven by a stub model: no network, no API key, no cost.

The stub stands in for the model only. Each planned session runs through the real runner (the
guard, Explore, the recorder's hooks, the in-process tools, Relate's MCP server on the store),
is saved in format 2, and then goes through what a paid run does next: the approvals file is
written from the plan, copies of the stores are built (judgments, cards, the people's commands,
grading), the web export ships the sessions of each site, and the acceptance checks pass. The
committed approval's assertion (test_agent_ledger.py, a strict xfail until the paid run) holds
on the stub's output.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
import relate
from claude_agent_sdk import AssistantMessage, ResultMessage, ToolUseBlock
from mcp import Client
from test_agent_ledger import assert_flagship_is_i2

from barid.agent import runner
from barid.agent.acceptance import accept
from barid.agent.build import ledger_from_sessions, record_chain
from barid.agent.cost import SIDE_CALL_USD, turn_cost
from barid.agent.guard import ESTIMATE_SAVING, LIST_QUERIES, READ_CYPHER, SEARCH
from barid.agent.horizon import store_instant
from barid.agent.inbox import build_cards
from barid.agent.mcp import McpExecutor
from barid.agent.recording import (
    PlannedSession,
    Run,
    card_findings,
    load_plan,
    record_plan,
    report_markdown,
    write_follow_ups,
)
from barid.agent.session import FORMAT, load_session
from barid.agent.settings import APPROVALS, QUERIES, AgentSettings
from barid.catalog import Catalog
from barid.export.sessions import sessions_json
from barid.store import clone, open_store

REPO = Path(__file__).resolve().parents[2]
CAMPUS, SNAPSHOT, HOTEL = "stores/qa-doh-campus.rl", "stores/qa-doh-campus-2025.rl", "stores/qa-doh-hotel.rl"
CHAIN = ("flagship", "s1", "s5", "campus-explore", "h2", "hotel-days")
"""Every kind of follow-up on both sites: the graded approval, an expectation and a confirmation,
a note superseded and a note retracted, and a plain approval on the hotel."""

pytestmark = [
    pytest.mark.cli,
    pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not on PATH"),
    pytest.mark.skipif(not (REPO / HOTEL).exists(), reason="the committed stores are not present"),
]


class Stub:
    """A model that asks for fixed tool calls, one per turn, then gives a fixed answer.

    Each turn is an assistant message with its usage, as the CLI streams it, so the recorder
    prices every call; the calls go through the session's own hooks, tools and store.
    """

    total: ClassVar[dict[str, int]] = {
        "input_tokens": 6,
        "output_tokens": 300,
        "cache_read_input_tokens": 20_000,
    }
    """The session's usage as the result reports it; its cost is priced from the table, as the SDK's is."""

    def __init__(self, store: Path, steps: list[tuple[str, dict[str, Any]]], report: dict[str, Any]) -> None:
        self.store, self.steps, self.report = store, steps, report

    async def __call__(self, prompt: str, options: Any) -> AsyncIterator[Any]:
        del prompt
        pre = options.hooks["PreToolUse"][0].hooks[0]
        post = options.hooks["PostToolUse"][0].hooks[0]
        usage = {"input_tokens": 6, "output_tokens": 300, "cache_creation_input_tokens": 2000}
        async with (
            Client(options.mcp_servers["barid"]["instance"]) as barid,
            McpExecutor.open(self.store) as relate_server,
        ):
            for n, (tool, args) in enumerate(self.steps):
                tid = f"toolu_{n}"
                yield AssistantMessage(
                    content=[ToolUseBlock(id=tid, name=tool, input=args)],
                    model="stub",
                    message_id=f"msg_{n}",
                    usage={**usage, "cache_read_input_tokens": 20_000 + 2_000 * n},
                )
                base = {"tool_name": tool, "tool_input": args, "tool_use_id": tid}
                hook = await pre({**base, "hook_event_name": "PreToolUse"}, tid, None)
                decision = hook["hookSpecificOutput"]
                if decision["permissionDecision"] != "allow":
                    continue
                effective = decision.get("updatedInput", args)
                name = tool.rsplit("__", 1)[-1]
                if tool == READ_CYPHER:
                    content = (await relate_server.call(name, effective)).content
                else:
                    called = await barid.call_tool(name, effective)
                    content = [b.model_dump(exclude_none=True) for b in called.content]
                await post({**base, "tool_input": effective, "tool_response": content}, tid, None)
        await pre(
            {"tool_name": "StructuredOutput", "tool_input": self.report, "tool_use_id": "out"}, "out", None
        )
        yield ResultMessage(
            subtype="success",
            duration_ms=900,
            duration_api_ms=800,
            is_error=False,
            num_turns=len(self.steps) + 1,
            session_id="stub",
            total_cost_usd=turn_cost(options.model, self.total) + SIDE_CALL_USD,
            usage=self.total,
            structured_output=self.report,
        )


def _q(query: str, **params: Any) -> tuple[str, dict[str, Any]]:
    return READ_CYPHER, {"statement": query, "parameters": params}


def _detail(fault: str) -> tuple[str, dict[str, Any]]:
    return _q("agent_fault_detail", fault=fault)


ASIDE_CARD = "C-ets_low_delta_t:ETS-ADM"
"""The flagship's first finding is about this card, so the approved one is its second."""


def _shows(session: str, card_ids: list[str], aside: str | None) -> list[tuple[str, dict[str, Any]]]:
    """Calls that show the session's planned capabilities."""
    fault = card_ids[0]
    return {
        "flagship": [
            _detail(str(aside)),
            (ESTIMATE_SAVING, {"fault_ids": [fault]}),
            _q("mv_outcomes", limit=20),
        ],
        # A search finds inbox cards too, which a build writes after the ledger: the session is
        # verified on a copy that has them, and by the building things it found.
        "s1": [(SEARCH, {"text": "Lecture Hall first floor classrooms"})],
        "s5": [
            (SEARCH, {"text": "Administration air handling unit"}),
            _q("agent_similar_days", day="ADM-M-CHW:2026-10-03", k=5),
        ],
        "campus-explore": [
            _q("MATCH (z:Zone {id: 'ENG-L1-Z2'})-[:HAS_SENSOR]->(p:Point) RETURN p.id AS id LIMIT 10"),
            _q("MATCH (p:Point)-[:POINT_OF]->(z:Zone {id: 'ENG-L1-Z2'}) RETURN p.id AS id LIMIT 10"),
        ],
        "h2": [
            (SEARCH, {"text": "ballroom air unit"}),
            _q("agent_affected", id="HTL-AHU-BALL", since="2026-05-01", until="2026-05-07", limit=20),
        ],
        "hotel-days": [_q("agent_similar_days", day="HTL-AHU-REST-M-CHW:2026-01-18", k=5)],
    }[session]


ALSO: dict[str, tuple[tuple[str, str], ...]] = {
    "s1": (
        ("C-zone_overcooled_unscheduled:LH-L1-Z3", "20250108T1000"),
        ("C-zone_overcooled_unscheduled:LH-L1-Z4", "20250108T1000"),
    ),
}
"""Cards of ended findings a standing command acts on, which a session's answer is also about: the
store holds such a card only once a judgment is about its finding, as the real answers will be."""


def _finding(fault: str, claim: str, action: str) -> dict[str, Any]:
    return {
        "claim": claim,
        "fault_ids": [fault],
        "entity_ids": [],
        "evidence": [{"query_id": "agent_fault_detail", "params": {"fault": fault}}],
        "recommended_action": action,
        "estimate_id": None,
        "confidence": 0.8,
    }


def _stub(planned: PlannedSession, store: Path, db: relate.Connection) -> Stub:
    """A stub for one planned session: its capabilities shown, its card's finding cited."""
    found = card_findings(db, str(planned.card))
    assert found is not None, planned.card
    fault = found[1][0]
    aside = card_findings(db, ASIDE_CARD) if planned.id == "flagship" else None
    aside_fault = aside[1][0] if aside else None
    steps = [(LIST_QUERIES, {}), _detail(fault), *_shows(planned.id, found[1], aside_fault)]
    findings = [_finding(fault, f"{fault} is the fault behind {planned.card}.", "Change the schedule.")]
    if aside_fault is not None:
        findings.insert(
            0, _finding(aside_fault, "The ETS returns chilled water too cold.", "Check the bypass.")
        )
    for card, before in ALSO.get(planned.id, ()):
        also = card_findings(db, card)
        assert also is not None, card
        fault = next(f for f in also[1] if f.rsplit(":", 1)[1] <= before)  # the episode then in front
        steps.append(_detail(fault))
        findings.append(_finding(fault, f"{fault} is behind {card} too.", "Check it on site."))
    report = {
        "building": planned.site,
        "summary": "Yes, one fault explains it. The data is simulated.",
        "open_questions": [],
        "findings": findings,
    }
    return Stub(store, steps, report)


def _strip(store: Path) -> None:
    """Leave a copied store as a fresh build would meet it: no cards and no ledger events yet."""
    db = open_store(store)
    try:
        for label in ("InboxItem", "LedgerEvent", "Decision", "Feedback"):
            db.execute(f"MATCH (n:{label}) DETACH DELETE n").consume()
    finally:
        db.close()


def _build(
    bundle: str,
    work: Path,
    sessions: Path,
    approvals: Path,
    *,
    by_cause: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, int]:
    """The store build's agent steps on a copy: the ledger, then the cards and the chain."""
    clone(REPO / bundle, work)
    _strip(work)
    counts = ledger_from_sessions(
        work, sessions, label=bundle, root=REPO, approvals=approvals, by_cause=by_cause
    )
    assert counts["agent_sessions_stale"] == 0, counts
    db = open_store(work)
    try:
        catalog = Catalog.load(QUERIES)
        build_cards(db, catalog, at=store_instant(db, catalog), by_cause=by_cause)
        return counts | record_chain(db, catalog, approvals, sessions=sessions)
    finally:
        db.close()


def _built_before_and_after(
    tmp_path: Path,
    sessions: Path,
    approvals: Path,
    planned: dict[str, PlannedSession],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path, dict[str, list[str]]]:
    """The 2026 campus built with no session (the standing commands on cards of ended findings wait,
    and the build says so), then each site's store built with its recorded sessions (none waits)."""
    before = _build(
        CAMPUS, tmp_path / "before", tmp_path / "none", approvals, by_cause=False, monkeypatch=monkeypatch
    )
    assert before["Judgment"] == 0 and before["commands_waiting"] > 0, before
    by_site = {site: [s for s in CHAIN if planned[s].site == site] for site in ("QA-DOH", "QA-DOH-HOTEL")}
    folders = {site: tmp_path / f"{site}-sessions" for site in by_site}
    for site, ids in by_site.items():
        folders[site].mkdir()
        for session in ids:
            shutil.copyfile(sessions / f"{session}.json", folders[site] / f"{session}.json")
    campus, hotel = tmp_path / "campus", tmp_path / "hotel"
    after = [
        _build(CAMPUS, campus, folders["QA-DOH"], approvals, by_cause=False, monkeypatch=monkeypatch),
        _build(HOTEL, hotel, folders["QA-DOH-HOTEL"], approvals, by_cause=True, monkeypatch=monkeypatch),
    ]
    assert [c["commands_waiting"] for c in after] == [0, 0], after
    return campus, hotel, by_site


def _rows(store: Path, statement: str) -> list[dict[str, Any]]:
    db = relate.connect(str(store), read_only=True)
    try:
        return [dict(r) for r in db.execute(statement).fetchall()]
    finally:
        db.close()


def test_the_stub_drives_the_whole_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = load_plan()
    planned = {s.id: s for s in plan.sessions}
    sessions = tmp_path / "sessions"

    async def stub_runner(
        question: str, *, store: Path, db: relate.Connection, settings: AgentSettings, **kw: Any
    ) -> Any:
        stub = _stub(planned[str(kw["question_id"])], store, db)
        return await runner.run_session(question, store=store, db=db, settings=settings, backend=stub, **kw)

    asked: list[Run] = []
    run = record_plan(
        plan,
        root=REPO,
        sessions=sessions,
        session_cap=plan.session_cap_usd,
        total_cap=plan.total_cap_usd,
        only=CHAIN,
        dry_run=False,
        consent=lambda r: asked.append(r) is None,
        say=lambda _line: None,
        runner=stub_runner,
        catalog=Catalog.load(QUERIES),
    )
    assert run.recorded == list(CHAIN) and len(asked) == 1 and asked[0].expected > 0

    # Saved in format 2, every call timed and priced, the site kept.
    for session in CHAIN:
        record = load_session(sessions / f"{session}.json")
        assert record.format == FORMAT == 2 and record.site == planned[session].site
        assert record.tool_calls and all(
            c.ms is not None and c.cost_usd is not None for c in record.tool_calls
        )

    # Resuming records nothing twice.
    again = record_plan(
        plan,
        root=REPO,
        sessions=sessions,
        session_cap=1.5,
        total_cap=12,
        only=CHAIN,
        dry_run=False,
        consent=lambda _r: pytest.fail("nothing is left to record"),
        say=lambda _line: None,
        runner=stub_runner,
        catalog=Catalog.load(QUERIES),
    )
    assert again.recorded == [] and all(r.done for r in again.rows)

    # The approvals file from the plan: the committed approval's assertion holds on it.
    approvals = tmp_path / "approvals.yaml"
    shutil.copyfile(APPROVALS, approvals)
    written = write_follow_ups(plan, sessions, approvals, root=REPO)
    assert_flagship_is_i2(written)
    assert [f.command.id for f in written.commands] == [s.id for s in plan.standing] + [
        s.id for p in plan.sessions for s in p.after if not s.graded
    ]

    campus, hotel, by_site = _built_before_and_after(tmp_path, sessions, approvals, planned, monkeypatch)
    landed = {
        r["id"]
        for store in (campus, hotel)
        for r in _rows(store, "MATCH (n) WHERE n:Decision OR n:Feedback RETURN n.id AS id")
    }
    want = {f"{'D' if s.kind == 'approve' else 'F'}-{s.id}" for s in plan.standing if s.kind != "retract"}
    assert want <= landed, want - landed
    retracted = {
        r["id"] for r in _rows(campus, "MATCH (f:Feedback {closed_reason: 'retracted'}) RETURN f.id AS id")
    }
    assert {f"F-{s.note}" for s in plan.standing if s.kind == "retract"} <= retracted, retracted

    decisions = _rows(
        campus, "MATCH (d:Decision)-[:DECIDES]->(c:InboxItem) RETURN d.kind AS kind, c.id AS card"
    )
    explained = _rows(
        campus,
        "MATCH (c:InboxItem)-[:EXPLAINED_BY]->(:Judgment {session: 'flagship'}) RETURN c.id AS card",
    )
    approved = _rows(
        campus,
        "MATCH (c:InboxItem)-[:EXPLAINED_BY]->(j:Judgment {session: 'flagship'}) "
        "WHERE j.approved_at IS NOT NULL RETURN c.id AS card",
    )
    assert all({"kind": "approve", "card": a["card"]} in decisions for a in approved), (decisions, explained)
    graded = _rows(
        campus, "MATCH (j:Judgment {session: 'flagship'}) WHERE j.graded_at IS NOT NULL RETURN j.id AS id"
    )
    assert len(graded) == 1, "the approved finding is graded by I2's Outcome"
    notes = {
        r["id"]: r
        for r in _rows(
            campus, "MATCH (f:Feedback) RETURN f.id AS id, f.kind AS kind, f.closed_reason AS closed"
        )
    }
    assert notes["F-expect-adm-saturday-registration"]["closed"] is None, "an expectation in force"
    assert notes["F-confirm-adm-saturday-fault"]["closed"] is None, "another role's confirmation beside it"
    assert notes["F-note-eng-z2-exam-setpoint"]["closed"] is not None, "the revised note supersedes it"
    assert notes["F-note-eng-z2-exams-extended"]["closed"] == "retracted"
    hotel_decisions = _rows(hotel, "MATCH (d:Decision)-[:DECIDES]->(c:InboxItem) RETURN c.id AS card")
    assert {"card": "C-function_space_unbooked_cooling:HTL-AHU-BALL:20260503T0800"} in hotel_decisions, (
        "the chief engineer's approval of the ballroom unit's card"
    )

    # The web export ships each site's sessions.
    for store, ids in ((campus, set(by_site["QA-DOH"])), (hotel, set(by_site["QA-DOH-HOTEL"]))):
        db = relate.connect(str(store), read_only=True)
        try:
            shipped = json.loads(sessions_json(db, sessions))
        finally:
            db.close()
        assert {s["record"]["id"] for s in shipped["sessions"]} == ids

    # The acceptance checks pass, judgments included.
    verdicts = accept(
        plan,
        sessions=sessions,
        root=REPO,
        catalog=Catalog.load(QUERIES),
        only=CHAIN,
        built={CAMPUS: campus, HOTEL: hotel},
    )
    failing = {v.session: v.problems for v in verdicts if not v.ok}
    assert failing == {}
    assert all(any("judgments checked" in n for n in v.notes) for v in verdicts)


def test_the_dry_run_spends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_model(*_a: Any, **_k: Any) -> Any:
        pytest.fail("a dry run must not reach the model")

    monkeypatch.setattr(runner, "run_session", no_model)
    monkeypatch.setattr(runner, "auth_status", no_model)
    monkeypatch.setattr(runner, "sign_in", no_model)
    lines: list[str] = []
    plan = load_plan()
    run = record_plan(
        plan,
        root=REPO,
        sessions=REPO / "src/barid/agent/sessions",
        session_cap=plan.session_cap_usd,
        total_cap=plan.total_cap_usd,
        dry_run=True,
        consent=no_model,
        say=lines.append,
        catalog=Catalog.load(QUERIES),
    )
    assert len(run.rows) == len(plan.sessions) and run.recorded == []
    text = "\n".join(lines)
    assert "Expected: $" in text and "Hard maximum: $" in text and "Dry run: nothing was recorded." in text
    assert run.hard_maximum > run.total_cap and 0 <= run.expected < run.total_cap  # 0 once all are recorded
    # Sessions with the same prompt prefix run back to back; the first of each group writes it.
    keys = [(r.session.store, r.session.explore) for r in run.rows]
    assert keys == sorted(keys, key=keys.index), "a group's sessions are consecutive"
    assert sum(r.first_of_group for r in run.rows) == len(
        {k for r, k in zip(run.rows, keys, strict=True) if not r.done}
    )
    # The committed report is this dry run's, not typed by hand.
    report = (REPO / "reports/agent/recording-plan.md").read_text(encoding="utf-8")
    assert report == report_markdown(run, plan, listing_chars=run.listing_chars)
