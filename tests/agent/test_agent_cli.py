"""``barid agent`` end to end. Commands that spawn ``relate serve`` are marked ``cli``."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import relate
from typer.testing import CliRunner

from barid.agent import build, cli, runner
from barid.agent.approvals import claim_digest, judgment_for, load_approvals
from barid.agent.guard import ESTIMATE_SAVING, GET_SCHEMA, LIST_QUERIES, READ_CYPHER
from barid.agent.ledger import judgment_id
from barid.agent.mcp import McpExecutor
from barid.agent.runner import run_session
from barid.agent.session import SessionRecord, load_session, save_session
from barid.agent.settings import APPROVALS, CAMPUS_BUNDLE, SESSIONS, SNAPSHOT, AgentSettings
from barid.catalog import Catalog
from barid.store import clone, open_store
from barid.stores.registry import STORES, BuildContext, stamp_bundle

invoke = CliRunner().invoke
needs_relate = pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not on PATH")
FAULTS = {
    "building": "QA-DOH-LH",
    "rule": "zone_overcooled_unscheduled",
    "status": None,
    "since": None,
    "until": None,
    "limit": 50,
}


def test_help_lists_every_command() -> None:
    out = invoke(cli.app, ["--help"]).output
    for command in ("ask", "replay", "demo", "findings", "approve", "grade", "ledger", "eval"):
        assert command in out


def test_findings_lists_the_claim_digests_approvals_name() -> None:
    record = load_session(SESSIONS / "flagship.json")
    out = invoke(cli.app, ["findings", record.id], terminal_width=200).output
    assert all(claim_digest(f.claim) in out for f in record.diagnosis.findings)
    assert "not quantified" in out
    assert invoke(cli.app, ["findings", "nope"]).exit_code == 1


def test_replay_of_a_missing_session_says_how_to_make_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("barid.agent.replay.SESSIONS", tmp_path)
    result = invoke(cli.app, ["demo"])
    assert result.exit_code == 1 and "barid agent record" in result.output


def test_ask_stops_when_not_logged_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(runner, "auth_status", lambda: False)
    result = invoke(cli.app, ["ask", "Is anything wrong?"])
    assert result.exit_code == 3 and "not logged in" in result.output


@pytest.mark.parametrize(
    ("said", "headline"),
    [
        ("Invalid API key · Fix external API key", "rejected the key"),
        ("Your credit balance is too low to access the Anthropic API.", "refused the request"),
    ],
)
def test_ask_explains_a_provider_refusal_with_a_next_step(
    monkeypatch: pytest.MonkeyPatch, said: str, headline: str
) -> None:
    """A judge's mistyped key or empty account gets a clear message, not "report it"."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")

    async def refused(question: str, **kwargs: Any) -> SessionRecord:
        raise RuntimeError(f"Claude Code returned an error result: {said} (exit code: 1)")

    monkeypatch.setattr(runner, "run_session", refused)
    result = invoke(cli.app, ["ask", "Is anything wrong?", "--yes", "--no-ledger"])
    assert result.exit_code == 3, result.output
    assert headline in result.output and said.split(" ·", maxsplit=1)[0] in result.output
    assert "barid demo" in result.output and "report it" not in result.output


def test_record_takes_another_model_only_for_a_rehearsal() -> None:
    result = invoke(cli.app, ["record", "--model", "claude-haiku-5-5", "--dry-run"])
    assert result.exit_code == 1 and "--model is for a rehearsal" in result.output


def test_ask_renders_and_writes_the_ledger_of_a_folder_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scripted: Callable[..., Any], ledger_graph: str
) -> None:
    store = tmp_path / "store"
    db = open_store(store)
    db.execute(ledger_graph).consume()
    db.close()
    report = {
        "building": "B",
        "summary": "Z1 is cooled while empty (simulated).",
        "open_questions": ["Who decides?"],
        "findings": [
            {
                "claim": "Z1 is cooled while empty.",
                "fault_ids": ["zone_overcooled_unscheduled:Z1:1"],
                "entity_ids": ["Z1"],
                "evidence": [{"query_id": "agent_faults", "params": {}}],
                "recommended_action": "Standby.",
                "estimate_id": None,
                "confidence": 0.7,
            }
        ],
    }
    model = scripted([(LIST_QUERIES, {})], report)

    async def fake(question: str, **kwargs: Any) -> SessionRecord:
        return await run_session(question, backend=model, **kwargs)

    monkeypatch.setattr(runner, "auth_status", lambda: True)
    monkeypatch.setattr(runner, "run_session", fake)
    monkeypatch.setattr(cli, "SESSIONS", tmp_path / "sessions")
    result = invoke(
        cli.app, ["ask", "Why is Z1 cold?", "--store", str(store), "--record", "--explore", "--yes"]
    )
    assert result.exit_code == 0, result.output
    assert "EXPLORE MODE" in result.output and "Z1 is cooled while empty." in result.output
    assert "high 0.70" in result.output and "not run in this session" in result.output
    assert "wrote 1 judgments" in result.output and list((tmp_path / "sessions").glob("ask-*.json"))
    check = relate.connect(str(store), read_only=True)
    assert check.execute("MATCH (j:Judgment) RETURN count(j) AS n").fetchall()[0]["n"] == 1
    check.close()


def test_ledger_commands_on_a_folder_store(tmp_path: Path, ledger_graph: str, catalog: Catalog) -> None:
    store = tmp_path / "store"
    db = open_store(store)
    db.execute(ledger_graph).consume()
    db.execute(
        "CREATE (:Judgment {id: 'J-1', model: 'claude-opus-5-5', claim: 'c', status: 'proposed'})"
        "-[:RECOMMENDS]->(:Intervention {id: 'INT-1', action: 'a', status: 'proposed'}), "
        "(:Judgment {id: 'J-2', model: 'claude-opus-5-5', claim: 'no estimate', status: 'proposed'})"
    ).consume()
    db.close()
    assert "no judgment recommends" in invoke(cli.app, ["grade", "--store", str(store)]).output
    approved = invoke(
        cli.app, ["approve", "J-1", "--store", str(store), "--work-order", "I1", "--applied-on", "2025-01-12"]
    )
    assert approved.exit_code == 0 and "intervention I1" in approved.output
    graded = invoke(cli.app, ["grade", "--store", str(store)])
    assert "J-1 via I1: verified_not_g14_compliant, 174,561 kWh_th" in graded.output
    shown = invoke(cli.app, ["ledger", "--store", str(store)])
    assert "claude-opus-5-5" in shown.output and "1.0" in shown.output
    trace = invoke(cli.app, ["ledger", "--store", str(store), "--judgment", "J-1"])
    assert trace.exit_code == 0 and '"verdict": "verified_not_g14_compliant"' in trace.output
    assert invoke(cli.app, ["ledger", "--store", str(store), "--judgment", "J-0"]).exit_code == 1
    assert invoke(cli.app, ["approve", "J-0", "--store", str(store)]).exit_code == 1
    unsized = ["approve", "J-2", "--store", str(store)]
    bare = invoke(cli.app, unsized)
    assert bare.exit_code == 1 and "name the work order" in bare.output
    new = invoke(cli.app, [*unsized, "--work-order", "WO-2"])
    assert new.exit_code == 1 and "state the action" in new.output
    stated = invoke(cli.app, [*unsized, "--work-order", "WO-2", "--action", "Rebalance the unit."])
    assert stated.exit_code == 0 and "intervention WO-2" in stated.output
    assert invoke(cli.app, ["grade", "--store", "stores/qa-doh-campus-2025.rl"]).exit_code != 0


async def _over_mcp(
    question: str, *, store: Path, db: relate.Connection, catalog: Catalog, model: Any, question_id: str
) -> SessionRecord:
    """Run a scripted session whose Cypher goes through the real Relate MCP server on ``store``."""
    async with McpExecutor.open(store) as executor:
        model.executor = executor
        return await run_session(
            question,
            store=store,
            db=db,
            catalog=catalog,
            settings=AgentSettings(),
            backend=model,
            question_id=question_id,
        )


def _model(scripted: Callable[..., Any], fault: str, *, schema: bool = False) -> Any:
    steps = [
        *([(GET_SCHEMA, {})] if schema else []),
        (READ_CYPHER, {"statement": "agent_faults", "parameters": FAULTS}),
        (READ_CYPHER, {"statement": "agent_fault_detail", "parameters": {"fault": fault}}),
        (ESTIMATE_SAVING, {"fault_ids": [fault]}),
    ]

    def report(model: Any) -> dict[str, Any]:
        return {
            "building": "QA-DOH-LH",
            "summary": "s",
            "open_questions": [],
            "findings": [
                {
                    "claim": "LH-L1-Z3 is cooled with no classes.",
                    "fault_ids": [fault],
                    "entity_ids": ["LH-L1-Z3", "LH-AHU-2", *(["qa-doh-campus-2025"] if schema else [])],
                    "evidence": [{"query_id": "agent_fault_detail", "params": {"fault": fault}}],
                    "recommended_action": "Standby.",
                    "estimate_id": model.estimates[0]["estimate_id"],
                    "confidence": 0.8,
                }
            ],
        }

    return scripted(steps, report)


def _record_with_mcp(
    bundle: Path, catalog: Catalog, scripted: Callable[..., Any], fault: str, *, schema: bool = False
) -> SessionRecord:
    db = relate.connect(str(bundle), read_only=True)
    model = _model(scripted, fault, schema=schema)
    return asyncio.run(
        _over_mcp(
            "Why is LH-L1-Z3 cold?", store=bundle, db=db, catalog=catalog, model=model, question_id="s1"
        )
    )


def _count(store: Path, label: str, where: str = "true") -> int:
    db = relate.connect(str(store), read_only=True)
    try:
        return int(db.execute(f"MATCH (n:{label}) WHERE {where} RETURN count(n) AS n").fetchall()[0]["n"])
    finally:
        db.close()


@pytest.mark.cli
@needs_relate
def test_a_recorded_session_ships_its_ledger_inside_a_bundle_that_still_replays(
    tmp_path: Path,
    *,
    monkeypatch: pytest.MonkeyPatch,
    bundle: Path,
    scripted: Callable[..., Any],
    fault_of: Callable[..., str],
) -> None:
    shipped = tmp_path / "campus.rl"
    shutil.copy(bundle, shipped)
    sessions = tmp_path / "sessions"
    fault = fault_of("zone_overcooled_unscheduled", "LH-L1-Z3")

    async def fake(question: str, **kwargs: Any) -> SessionRecord:
        kwargs.pop("settings")
        return await _over_mcp(question, model=_model(scripted, fault), **kwargs)

    monkeypatch.setattr(cli, "SESSIONS", sessions)
    db = relate.connect(str(shipped), read_only=True)
    try:
        record = asyncio.run(
            fake(
                cli.load_questions()[0].question,
                store=shipped,
                db=db,
                catalog=Catalog.load(cli.QUERIES),
                settings=AgentSettings(),
                question_id="s1",
            )
        )
    finally:
        db.close()
    save_session(record, sessions)
    result = invoke(cli.app, ["ship-ledger", "--store", str(shipped)])
    assert result.exit_code == 0, result.output
    assert "'Judgment': 1" in result.output and "'agent_sessions_stale': 0" in result.output
    assert (
        invoke(cli.app, ["eval", "--store", str(shipped), "--out", str(tmp_path / "report")]).exit_code == 0
    )
    assert (sessions / "s1.json").exists() and load_session(sessions / "s1.json").store == str(shipped)
    assert _count(shipped, "Judgment") == 1 and _count(shipped, "QueryRun") == 1
    # the bundle's own interventions stay; the agent proposals already in it are replaced
    assert _count(shipped, "Intervention") == _count(bundle, "Intervention", "n.proposed_by IS NULL") + 1
    summary = json.loads((tmp_path / "report" / "eval.json").read_text())
    assert summary["replayed_ok"] == 1 and summary["headline"]["compliance"] == 1.0

    # the shipped ledger does not disturb replay, and shipping again changes nothing
    assert invoke(cli.app, ["replay", str(sessions / "s1.json"), "--store", str(shipped)]).exit_code == 0
    assert "'Judgment': 1" in invoke(cli.app, ["ship-ledger", "--store", str(shipped)]).output
    assert _count(shipped, "Judgment") == 1 and _count(shipped, "QueryRun") == 1

    stale = load_session(sessions / "s1.json")
    stale.tool_calls[0].digest = "sha256:stale"
    save_session(stale.model_copy(update={"id": "stale"}), sessions)
    shipped_again = invoke(cli.app, ["ship-ledger", "--store", str(shipped)])
    assert "1 sessions do not verify" in shipped_again.output and _count(shipped, "Judgment") == 1


@pytest.mark.cli
@needs_relate
def test_a_session_recorded_on_the_stamped_bundle_verifies_on_the_unstamped_work_store(
    tmp_path: Path,
    *,
    bundle: Path,
    catalog: Catalog,
    scripted: Callable[..., Any],
    fault_of: Callable[..., str],
) -> None:
    """The registry stamps the Bundle node after the ledger hook, so the hook sees a store without it."""
    stamped = clone(bundle, tmp_path / "stamped")
    stamp_bundle(stamped, STORES["qa-doh-campus-2025"])
    work = clone(bundle, tmp_path / "work")
    db = open_store(work)
    db.execute("MATCH (b:Bundle) DETACH DELETE b").consume()
    db.close()
    fault = fault_of("zone_overcooled_unscheduled", "LH-L1-Z3")
    record = _record_with_mcp(stamped, catalog, scripted, fault, schema=True)
    assert record.tool_calls[0].tool == GET_SCHEMA and record.tool_calls[0].digest
    save_session(record, tmp_path / "sessions")
    counts = build.ledger_from_sessions(work, tmp_path / "sessions")
    assert counts["agent_sessions"] == 1 and counts["agent_sessions_stale"] == 0, counts


def _ledger(store: Path) -> list[dict[str, Any]]:
    db = relate.connect(str(store), read_only=True)
    try:
        rows = db.execute(
            "MATCH (n) WHERE n:Judgment OR n:QueryRun OR n:Intervention "
            "RETURN n.id AS id, properties(n) AS p ORDER BY id LIMIT 1000"
        ).fetchall()
    finally:
        db.close()
    return [dict(r) for r in rows]


@pytest.mark.cli
@needs_relate
def test_the_ledger_hook_verifies_on_the_recorded_snapshot_and_applies_the_approvals(
    tmp_path: Path,
    *,
    bundle: Path,
    catalog: Catalog,
    scripted: Callable[..., Any],
    fault_of: Callable[..., str],
) -> None:
    """The 2026 campus carries judgments verified on the snapshot, approved and graded at fixed times."""
    root = tmp_path / "repo"
    (root / "stores").mkdir(parents=True)
    snapshot = root / "stores" / "snapshot.rl"
    shutil.copy(bundle, snapshot)
    fault = fault_of("zone_overcooled_unscheduled", "LH-L1-Z3")
    record = _record_with_mcp(snapshot, catalog, scripted, fault).model_copy(
        update={"store": "stores/snapshot.rl"}
    )
    assert record.as_of is not None
    day = dt.date.fromisoformat(record.as_of)  # the bundle's last day: the work is applied on it
    sessions = tmp_path / "sessions"
    save_session(record, sessions)
    approvals = tmp_path / "approvals.yaml"
    approvals.write_text(
        f"graded_at: {day + dt.timedelta(days=1)}T09:00:00+03:00\napprovals:\n"
        f"  - {{session: s1, finding: 1, claim: {claim_digest(record.diagnosis.findings[0].claim)}, "
        f"work_order: I1, by: facility-manager, approved_at: {day}T10:00:00+03:00, applied_on: {day}}}\n",
        encoding="utf-8",
    )

    def campus(name: str, *, at: Path = root) -> tuple[dict[str, int], Path]:
        work = clone(bundle, tmp_path / name)
        counts = build.ledger_from_sessions(
            work, sessions, label="stores/campus.rl", root=at, approvals=approvals
        )
        return counts, work

    counts, work = campus("first")
    assert counts["agent_sessions"] == 1 and counts["agent_sessions_stale"] == 0, counts
    assert counts["agent_approvals"] == 1 and counts["agent_graded"] == 1, counts
    jid = judgment_id(record.id, 0, record.diagnosis.findings[0].claim)
    trace = invoke(cli.app, ["ledger", "--store", str(work), "--judgment", jid])
    shown = json.loads(trace.output)["judgment"]
    assert shown["as_of"] == record.as_of and shown["status"] == "verified"
    assert shown["approved_at"] == f"{day}T10:00:00+03:00"
    assert shown["graded_at"] == f"{day + dt.timedelta(days=1)}T09:00:00+03:00"
    assert _ledger(work) == _ledger(campus("again")[1])  # a rebuild is the same store

    missing, _ = campus("elsewhere", at=tmp_path / "no-repo")  # the snapshot is not there
    assert missing["agent_sessions_stale"] == 1 and missing["agent_approvals_pending"] == 1, missing


@pytest.mark.cli
@needs_relate
def test_replay_eval_and_the_ledger_loop_through_relate_serve(
    tmp_path: Path,
    *,
    monkeypatch: pytest.MonkeyPatch,
    bundle: Path,
    catalog: Catalog,
    scripted: Callable[..., Any],
    fault_of: Callable[..., str],
) -> None:
    record = _record_with_mcp(bundle, catalog, scripted, fault_of("zone_overcooled_unscheduled", "LH-L1-Z3"))
    sessions = tmp_path / "sessions"
    path = save_session(record, sessions)
    replayed = invoke(cli.app, ["replay", str(path)])
    assert replayed.exit_code == 0, replayed.output
    assert "Re-resolved diagnosis matches the recording." in replayed.output

    monkeypatch.setattr(cli, "SESSIONS", sessions)
    scored = invoke(cli.app, ["eval", "--store", str(bundle), "--out", str(tmp_path / "report")])
    assert scored.exit_code == 0, scored.output
    summary = json.loads((tmp_path / "report" / "eval.json").read_text())
    assert (
        summary["questions"] == 1 and summary["replayed_ok"] == 1 and summary["headline"]["compliance"] == 1.0
    )

    folder = clone(bundle, tmp_path / "campus")
    written = invoke(cli.app, ["replay", str(path), "--store", str(folder), "--ledger"])
    assert written.exit_code == 0 and "wrote 1 judgments" in written.output, written.output
    judgment = (
        relate.connect(str(folder), read_only=True).execute("MATCH (j:Judgment) RETURN j.id AS id").fetchall()
    )
    assert (
        invoke(
            cli.app, ["approve", str(judgment[0]["id"]), "--store", str(folder), "--work-order", "I1"]
        ).exit_code
        == 0
    )
    assert "via I1" in invoke(cli.app, ["grade", "--store", str(folder)]).output

    tampered = load_session(path).model_copy(update={"question": "x"})
    tampered.tool_calls[0].digest = "sha256:stale"
    stale = save_session(tampered.model_copy(update={"id": "stale"}), sessions)
    failed = invoke(cli.app, ["replay", str(stale)])
    assert failed.exit_code == 1 and "different result" in failed.output


@pytest.mark.cli
@needs_relate
@pytest.mark.parametrize("session", sorted(SESSIONS.glob("*.json")), ids=lambda p: p.stem)
def test_committed_sessions_replay_against_the_committed_bundle(session: Path) -> None:
    result = invoke(cli.app, ["replay", str(session)])
    assert result.exit_code == 0, result.output


def test_the_committed_campus_carries_each_approval_graded_and_the_snapshot_its_proposal(
    catalog: Catalog,
) -> None:
    approvals = load_approvals(APPROVALS)
    for approval in approvals.approvals:
        record = load_session(SESSIONS / f"{approval.session}.json")
        jid = judgment_for(approval, record)
        stores = {}
        for store in (SNAPSHOT, CAMPUS_BUNDLE):
            db = relate.connect(str(store), read_only=True)
            try:
                rows = db.execute(catalog.get("agent_judgment_trace").statement, {"judgment": jid}).fetchall()
                assert rows, f"{store.name} lacks {jid}"
                stores[store] = dict(rows[0])
            finally:
                db.close()
        before, after = stores[SNAPSHOT], stores[CAMPUS_BUNDLE]
        assert before["judgment"]["status"] == "proposed" and before["judgment"]["as_of"] == record.as_of
        assert after["judgment"]["as_of"] == record.as_of
        assert after["judgment"]["approved_at"] == approval.approved_at.isoformat()
        assert after["judgment"]["graded_at"] == approvals.graded_at.isoformat()
        assert after["intervention"]["id"] == approval.work_order
        assert after["intervention"]["applied_on"] == approval.applied_on.isoformat()
        assert after["judgment"]["outcome_verdict"] == after["outcome"]["verdict"] is not None


@pytest.mark.cli
@needs_relate
def test_the_post_build_hook_writes_no_ledger_without_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ledger_graph: str
) -> None:
    store = tmp_path / "work"
    db = open_store(store)
    db.execute(ledger_graph).consume()
    db.close()
    monkeypatch.setattr(build, "SESSIONS", tmp_path / "none")
    context = BuildContext(store_id="x", root=tmp_path, work_dir=store, data_dir=tmp_path)
    assert build.write_agent_ledger(context) == {
        "Judgment": 0,
        "QueryRun": 0,
        "agent_sessions": 0,
        "agent_sessions_stale": 0,
        "agent_approvals": 0,
        "agent_approvals_pending": len(load_approvals(APPROVALS).approvals),  # each waits for its session
        "agent_graded": 0,
    }
