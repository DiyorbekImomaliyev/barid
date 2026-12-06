"""A full session with a scripted model, its record, and its replay."""

from __future__ import annotations

import asyncio
import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import relate

from barid import obs
from barid.agent import runner
from barid.agent.guard import ALLOWED_TOOLS, ESTIMATE_SAVING, GET_SCHEMA, LIST_QUERIES, READ_CYPHER, Guard
from barid.agent.horizon import store_horizon
from barid.agent.mcp import McpExecutor
from barid.agent.replay import replay, resolve_session, resolve_store
from barid.agent.runner import Recorder, build_options, run_session
from barid.agent.session import SessionRecord, ToolCall, listing_digest, load_session, save_session
from barid.agent.settings import REPO_ROOT, SESSIONS, AgentSettings
from barid.agent.tools import Toolbox
from barid.catalog import Catalog

FAULTS = {
    "building": "QA-DOH-ENG",
    "rule": "ahu_cooling_on_weekend",
    "status": None,
    "since": None,
    "until": None,
}


def _steps(fault: str) -> list[tuple[str, dict[str, Any]]]:
    return [
        (LIST_QUERIES, {}),
        (READ_CYPHER, {"statement": "MATCH (f:Fault) RETURN f LIMIT 3", "parameters": {}}),
        (READ_CYPHER, {"statement": "agent_faults", "parameters": {**FAULTS, "limit": 10}}),
        (READ_CYPHER, {"statement": "agent_fault_detail", "parameters": {"fault": fault}}),
        (ESTIMATE_SAVING, {"fault_ids": [fault]}),
        (ESTIMATE_SAVING, {"fault_ids": ["no-such-fault"]}),
        (GET_SCHEMA, {}),
        ("Bash", {"command": "ls"}),
    ]


def _report(fault: str) -> Callable[[Any], dict[str, Any]]:
    def build(script: Any) -> dict[str, Any]:
        return {
            "building": "QA-DOH-ENG",
            "summary": "ENG-AHU-1 cooled the closed building on weekends (simulated data).",
            "open_questions": ["Who left the override on?"],
            "findings": [
                {
                    "claim": "ENG-AHU-1 ran on weekends.",
                    "fault_ids": [fault],
                    "entity_ids": ["ENG-AHU-1", "QA-DOH-ENG"],
                    "evidence": [
                        {"query_id": "agent_faults", "params": {**FAULTS, "limit": 10}},
                        {"query_id": "agent_fault_detail", "params": {"fault": fault}},
                    ],
                    "recommended_action": "Remove Friday and Saturday from its schedule.",
                    "estimate_id": script.estimates[0]["estimate_id"],
                    "confidence": 0.85,
                }
            ],
        }

    return build


@pytest.fixture
def session(
    bundle: Path,
    bundle_db: relate.Connection,
    catalog: Catalog,
    scripted: Callable[..., Any],
    fault_of: Callable[..., str],
) -> tuple[SessionRecord, Any]:
    fault = fault_of("ahu_cooling_on_weekend", "ENG-AHU-1")
    model = scripted(_steps(fault), _report(fault))
    record = asyncio.run(
        run_session(
            "Was anything running while Engineering was closed?",
            store=bundle,
            db=bundle_db,
            catalog=catalog,
            settings=AgentSettings(model="claude-haiku-5-5"),
            backend=model,
            question_id="scripted",
        )
    )
    return record, model


def test_a_session_logs_its_cost_and_traces_each_catalogue_query(
    bundle: Path,
    bundle_db: relate.Connection,
    catalog: Catalog,
    scripted: Callable[..., Any],
    fault_of: Callable[..., str],
) -> None:
    fault = fault_of("ahu_cooling_on_weekend", "ENG-AHU-1")
    with obs.capture() as seen:
        record = asyncio.run(
            run_session(
                "Was anything running while Engineering was closed?",
                store=bundle,
                db=bundle_db,
                catalog=catalog,
                settings=AgentSettings(model="claude-haiku-5-5"),
                backend=scripted(_steps(fault), _report(fault)),
                question_id="scripted",
            )
        )
    (event,) = seen.named("agent.session")
    assert event["cost_usd"] == record.usage.cost_usd and event["model"] == "claude-haiku-5-5"
    assert [t.query_id for t in seen.traces] == ["agent_faults", "agent_fault_detail"]
    assert all(t.surface == "mcp" and t.ms >= 0 for t in seen.traces)
    assert "params_digest" not in record.model_dump_json(), "traces stay out of the record"


def test_the_record_holds_every_call_and_decision(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog
) -> None:
    record, model = session
    calls = record.tool_calls
    assert [c.decision for c in calls] == [
        "allow",
        "deny",
        "allow",
        "allow",
        "allow",
        "allow",
        "allow",
        "deny",
    ]
    assert calls[1].reason.startswith("read_cypher only runs catalogue queries")
    assert calls[2].query_id == "agent_faults" and calls[2].row_count == 1 and calls[2].digest
    assert calls[5].error and "unknown fault ids" in calls[5].error
    assert calls[6].digest and calls[7].tool == "Bash"
    # the model saw a compact Cypher result, not Relate's plan and timings
    compact = [s for s in model.seen if s]
    text = json.loads(compact[0]["hookSpecificOutput"]["updatedMCPToolOutput"][0]["text"])
    assert set(text) == {"row_count", "columns", "rows"}
    assert model.decisions[2]["updatedInput"]["statement"].startswith("MATCH (f:Fault)")
    assert record.id == "scripted" and record.store == "stores/qa-doh-campus-2025.rl"
    horizon = store_horizon(bundle_db, catalog)
    assert horizon is not None and record.as_of == horizon.last_day.isoformat()  # not when recorded
    assert (
        record.usage.input_tokens,
        record.usage.cache_read_tokens,
        record.usage.cache_creation_tokens,
    ) == (
        120,
        900,
        300,
    )
    assert record.usage.cost_usd == pytest.approx(0.012) and record.usage.num_turns == 9
    assert record.stop_reason == "success" and record.report is not None


def test_the_diagnosis_takes_its_facts_from_code(session: tuple[SessionRecord, Any]) -> None:
    record, _ = session
    (finding,) = record.diagnosis.findings
    assert finding.severity is not None and finding.severity_level
    assert [e.call for e in finding.evidence] == [3, 4] and finding.backed
    assert finding.saving is not None and finding.saving.estimate_id == record.estimates[0].estimate_id
    assert finding.path[-1] == "ENG-AHU-1" and finding.unknown_ids == [] and finding.issues == []


def test_replay_verifies_every_digest(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog, direct: Any
) -> None:
    record, _ = session
    result = asyncio.run(replay(record, db=bundle_db, catalog=catalog, executor=direct))
    assert result.ok, result.failures
    assert [c.note for c in result.checks][1] == "still denied"
    assert result.checks[5].note == "failed again"


def test_replay_fails_loudly_when_anything_changed(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog, direct: Any
) -> None:
    record, _ = session
    calls = [c.model_copy() for c in record.tool_calls]
    calls[2].digest = "sha256:graph-changed"
    calls[1].decision = "allow"
    calls[7].decision = "allow"
    calls[5].error = None
    calls[0] = calls[0].model_copy(update={"decision": "deny"})
    tampered = record.model_copy(update={"tool_calls": calls})
    result = asyncio.run(replay(tampered, db=bundle_db, catalog=catalog, executor=direct))
    notes = {c.n: c.note for c in result.failures}
    assert set(notes) == {1, 2, 3, 6, 8}
    assert "different result" in notes[3]
    assert notes[1] == "was denied when recorded, is allowed now" and notes[2].startswith("is denied now")
    assert notes[6] == "estimate_saving: different result (None rows)"
    assert not result.ok


def test_a_text_only_change_passes_and_is_reported(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog, direct: Any
) -> None:
    record, _ = session
    calls = [c.model_copy() for c in record.tool_calls]
    calls[3].fingerprint = "sha256:old-text"
    result = asyncio.run(
        replay(
            record.model_copy(update={"tool_calls": calls}), db=bundle_db, catalog=catalog, executor=direct
        )
    )
    assert result.ok, result.failures
    assert [c.n for c in result.text_changed] == [4]
    assert result.text_changed[0].note.endswith(", text changed")


def test_a_row_change_fails_even_when_the_text_changed(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog, direct: Any
) -> None:
    record, _ = session
    calls = [c.model_copy() for c in record.tool_calls]
    calls[3].fingerprint = "sha256:old-text"
    calls[3].digest = "sha256:other-rows"
    result = asyncio.run(
        replay(
            record.model_copy(update={"tool_calls": calls}), db=bundle_db, catalog=catalog, executor=direct
        )
    )
    assert [c.n for c in result.failures] == [4] and not result.ok
    assert result.text_changed == []


def test_the_listing_digest_ignores_statements_but_not_entries(catalog: Catalog) -> None:
    # Shape 2 still shows each entry's statement; sessions recorded with it replay against it.
    listing = Toolbox(db=None, guard=Guard(catalog), listing=2).list_queries()  # type: ignore[arg-type]
    base = listing_digest(listing)
    edited = [{**e, "statement": e["statement"] + " // edited"} for e in listing]
    assert listing_digest(edited) == base
    assert listing_digest(listing[1:]) != base
    assert listing_digest([*listing, {**listing[0], "id": "extra"}]) != base
    assert listing_digest([listing[1], listing[0], *listing[2:]]) != base
    assert listing_digest([{**listing[0], "title": "other"}, *listing[1:]]) != base


def test_a_listing_matches_while_the_entries_shown_are_unchanged(catalog: Catalog) -> None:
    listing = Toolbox(db=None, guard=Guard(catalog)).list_queries()  # type: ignore[arg-type]
    shown = [str(e["id"]) for e in listing[:-1]]
    recorded = listing_digest(listing[:-1])
    assert listing_digest(listing, only=shown) == recorded  # one entry added since
    assert listing_digest(listing[1:], only=shown) != recorded  # one the model saw is gone
    assert listing_digest([{**listing[0], "title": "other"}, *listing[1:]], only=shown) != recorded


def test_a_grown_listing_replays_and_a_changed_one_fails(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog, direct: Any
) -> None:
    record, _ = session
    listing = Toolbox(db=None, guard=Guard(catalog)).list_queries()  # type: ignore[arg-type]
    n = next(i for i, c in enumerate(record.tool_calls) if c.tool == LIST_QUERIES)
    assert record.tool_calls[n].listing == [str(e["id"]) for e in listing]

    def replayed(shown: list[dict[str, Any]]) -> Any:
        calls = [c.model_copy() for c in record.tool_calls]
        calls[n].listing, calls[n].digest = [str(e["id"]) for e in shown], listing_digest(shown)
        updated = record.model_copy(update={"tool_calls": calls})
        return asyncio.run(replay(updated, db=bundle_db, catalog=catalog, executor=direct))

    grown = replayed(listing[:-1])  # recorded before the last entry existed
    assert grown.ok, grown.failures
    assert grown.checks[n].note.endswith(f"({len(listing) - 1} shown when recorded, 1 added since)")
    reworded = replayed([{**listing[0], "title": "what the model read then"}, *listing[1:]])
    assert [c.n for c in reworded.failures] == [n + 1]
    removed = replayed([*listing, {**listing[0], "id": "agent_zz_gone"}])
    assert [c.n for c in removed.failures] == [n + 1]


@pytest.mark.parametrize("path", sorted(SESSIONS.glob("*.json")), ids=lambda p: p.stem)
def test_every_recorded_session_replays_green(path: Path, catalog: Catalog) -> None:
    """Through Relate's MCP server, as ``barid agent replay`` runs it."""
    record = load_session(path)
    store = resolve_store(record, None)
    if not store.exists():
        pytest.skip("campus store not built")
    db = relate.connect(str(store), read_only=True)

    async def run() -> Any:
        async with McpExecutor.open(store, explore=record.explore) as executor:
            return await replay(record, db=db, catalog=catalog, executor=executor)

    try:
        result = asyncio.run(run())
    finally:
        db.close()
    assert result.ok, result.failures
    # A statement's text may change after a recording; such a call must still return the same rows.
    assert all(c.ok and c.expected == c.actual for c in result.text_changed)


def test_replay_notices_a_changed_diagnosis(
    session: tuple[SessionRecord, Any], bundle_db: relate.Connection, catalog: Catalog, direct: Any
) -> None:
    record, _ = session
    edited = record.diagnosis.model_copy(update={"summary": "edited"})
    result = asyncio.run(
        replay(
            record.model_copy(update={"diagnosis": edited}), db=bundle_db, catalog=catalog, executor=direct
        )
    )
    assert all(c.ok for c in result.checks) and not result.diagnosis_matches and not result.ok


def test_a_session_without_a_report_is_recorded_as_such(
    bundle: Path, bundle_db: relate.Connection, catalog: Catalog, scripted: Callable[..., Any]
) -> None:
    model = scripted([(LIST_QUERIES, {})], None, "error_max_budget_usd")
    record = asyncio.run(
        run_session("q", store=bundle, db=bundle_db, catalog=catalog, settings=AgentSettings(), backend=model)
    )
    assert record.report is None and record.diagnosis.issues == ["session stopped: error_max_budget_usd"]
    assert record.id.startswith("ask-")
    bad = scripted([], {"building": "B"})
    record = asyncio.run(
        run_session("q", store=bundle, db=bundle_db, catalog=catalog, settings=AgentSettings(), backend=bad)
    )
    assert record.report is None and (record.report_error or "").startswith(
        "structured output did not validate"
    )


def test_a_session_must_end_with_a_result(
    bundle: Path, bundle_db: relate.Connection, catalog: Catalog
) -> None:
    async def silent(prompt: str, options: Any) -> Any:
        if False:
            yield None

    with pytest.raises(RuntimeError, match="without a result"):
        asyncio.run(
            run_session(
                "q", store=bundle, db=bundle_db, catalog=catalog, settings=AgentSettings(), backend=silent
            )
        )


def test_options_lock_the_session_down(bundle: Path, bundle_db: relate.Connection, catalog: Catalog) -> None:
    guard = Guard(catalog)
    options = build_options(
        bundle,
        AgentSettings(explore=True),
        Recorder(guard),
        Toolbox(db=bundle_db, guard=guard),
        system="the prompt",
    )
    assert options.system_prompt == "the prompt"
    assert options.tools == [] and options.setting_sources == [] and options.strict_mcp_config
    assert options.permission_mode == "dontAsk" and options.allowed_tools == list(ALLOWED_TOOLS)
    assert options.model == "claude-opus-5-5" and options.max_turns and options.max_budget_usd
    relate_server = options.mcp_servers["relate"]
    assert relate_server["args"][:2] == ["--no-agent-mode", "serve"]
    assert "--read-only" in relate_server["args"] and relate_server["args"][-1] == "--safe"
    assert relate_server["env"] == {"DO_NOT_TRACK": "1", "RELATE_AGENT_MODE": "0"}
    assert options.hooks["PreToolUse"][0].on_failure == "block"
    assert options.output_format["type"] == "json_schema"


def test_recorder_ignores_results_of_unknown_calls(catalog: Catalog) -> None:
    recorder = Recorder(Guard(catalog))
    assert recorder.after("nope", READ_CYPHER, []) == {} and recorder.failed("nope", "x") == {}


def test_auth_status_reads_the_cli_json(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert args[1:] == ["auth", "status", "--json"] and "CLAUDECODE" not in kwargs["env"]
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"loggedIn": True}), stderr="")

    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setattr(runner.subprocess, "run", fake)
    assert runner.auth_status()
    monkeypatch.setattr(
        runner.subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 1, "", "")
    )
    assert not runner.auth_status()


def test_sessions_resolve_by_id_or_path(tmp_path: Path, session: tuple[SessionRecord, Any]) -> None:
    record, _ = session
    path = save_session(record, tmp_path)
    assert resolve_session(path) == path and load_session(path) == record
    with pytest.raises(FileNotFoundError):
        resolve_session("no-such-session")
    assert resolve_store(record, None) == REPO_ROOT / "stores" / "qa-doh-campus-2025.rl"
    assert resolve_store(record, tmp_path) == tmp_path
    elsewhere = record.model_copy(update={"store": str(tmp_path / "x")})
    assert resolve_store(elsewhere, None) == tmp_path / "x"


def test_tool_calls_keep_their_order(session: tuple[SessionRecord, Any]) -> None:
    record, _ = session
    assert [c.n for c in record.tool_calls] == list(range(1, 9))
    assert all(isinstance(c, ToolCall) for c in record.tool_calls)
