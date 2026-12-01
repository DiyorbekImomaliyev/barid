"""Digests, result reduction, the session file and the two answer schemas."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from barid.agent.diagnosis import AgentReport, Diagnosis, Evidence, Finding, output_schema
from barid.agent.digest import canonical, digest, rows_digest, schema_digest
from barid.agent.guard import GET_SCHEMA, LIST_QUERIES, READ_CYPHER
from barid.agent.horizon import Horizon
from barid.agent.prompt import prompt_hash, system_prompt
from barid.agent.session import (
    SessionRecord,
    ToolCall,
    Usage,
    content_text,
    load_session,
    result_facts,
    save_session,
)
from barid.agent.settings import (
    ALLOWED_MODELS,
    CAMPUS_BUNDLE,
    DEFAULT_MODEL,
    MODEL_ENV,
    SNAPSHOT,
    model_from_env,
    store_label,
)
from barid.agent.tools import (
    ENHANCED_SCHEMA_DESCRIPTION,
    ESTIMATE_DESCRIPTION,
    LIST_DESCRIPTION,
    SEARCH_DESCRIPTION,
)


def _mcp(payload: Any) -> list[dict[str, Any]]:
    return [{"type": "text", "text": json.dumps(payload)}]


def test_canonical_json_ignores_key_order() -> None:
    assert canonical({"b": 1, "a": [1, {"d": 2, "c": 3}]}) == '{"a":[1,{"c":3,"d":2}],"b":1}'
    assert digest({"x": 1, "y": 2}) == digest({"y": 2, "x": 1})
    assert digest("a").startswith("sha256:") and len(digest("a")) == 7 + 64


def test_cypher_digest_covers_rows_not_timings_or_plan() -> None:
    first = result_facts(
        READ_CYPHER, _mcp({"columns": ["n"], "rows": [{"n": 1}], "elapsed_ms": 1.2, "plan": {"a": 1}})
    )
    again = result_facts(
        READ_CYPHER, _mcp({"columns": ["n"], "rows": [{"n": 1}], "elapsed_ms": 9.9, "plan": {}})
    )
    other = result_facts(READ_CYPHER, _mcp({"columns": ["n"], "rows": [{"n": 2}]}))
    assert first.digest == again.digest == rows_digest(["n"], [{"n": 1}]) != other.digest
    assert first.row_count == 1 and first.error is None
    assert json.loads(first.model_text or "") == {"row_count": 1, "columns": ["n"], "rows": [{"n": 1}]}


def test_cypher_errors_are_kept() -> None:
    facts = result_facts(READ_CYPHER, {"content": _mcp({"columns": [], "rows": [], "error": "boom"})})
    assert facts.error == "boom" and json.loads(facts.model_text or "")["error"] == "boom"


def test_schema_digest_ignores_the_ledger() -> None:
    twin = {"Zone": {"count": 2, "relationships": {"HAS_ROOM": {"direction": "out"}}, "type": "node"}}
    grown = {
        **twin,
        "Judgment": {"count": 7, "relationships": {"ABOUT": {}}},
        "Fault": {"count": 1, "relationships": {"ON": {}}},
    }
    twin_with_fault = {**twin, "Fault": {"count": 1, "relationships": {"ON": {}}}}
    assert schema_digest(grown) == schema_digest(twin_with_fault)
    stray = {"Zone": {**twin["Zone"], "relationships": {"HAS_ROOM": {"direction": "out"}, "APPLIED_TO": {}}}}
    assert schema_digest(stray) == schema_digest(twin)
    facts = result_facts(GET_SCHEMA, _mcp(grown))
    assert facts.digest == schema_digest(grown) and facts.row_count == 3 and facts.model_text is None


def test_schema_digest_ignores_the_bundle_provenance_node() -> None:
    twin = {"Zone": {"count": 2, "relationships": {}, "type": "node"}}
    stamped = {**twin, "Bundle": {"count": 1, "properties": {"licence": {"type": "String"}}, "type": "node"}}
    assert schema_digest(stamped) == schema_digest(twin)


def test_barid_tool_results_and_plain_text() -> None:
    listing = result_facts(LIST_QUERIES, _mcp([{"id": "a"}, {"id": "b"}]))
    assert listing.row_count == 2 and listing.digest == digest([{"id": "a"}, {"id": "b"}])
    failed = result_facts(LIST_QUERIES, _mcp({"error": "nope"}))
    assert failed.error == "nope" and failed.row_count is None
    text = result_facts(READ_CYPHER, "Error: syntax error")
    assert text.digest == digest("Error: syntax error") and text.row_count is None
    assert content_text(42) == "42"


def test_report_schema_has_no_severity_or_saving_amount() -> None:
    schema = output_schema()
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text
    finding = schema["properties"]["findings"]["items"]["properties"]
    assert "severity" not in finding and "kwh" not in text
    assert {"claim", "fault_ids", "entity_ids", "evidence", "estimate_id", "confidence"} <= set(finding)


def _report(**changes: Any) -> dict[str, Any]:
    finding = {
        "claim": "c",
        "fault_ids": [],
        "entity_ids": ["Z1"],
        "evidence": [{"query_id": "agent_faults", "params": {}}],
        "recommended_action": "a",
        "estimate_id": None,
        "confidence": 0.5,
    }
    finding.update(changes)
    return {"building": "B", "summary": "s", "findings": [finding], "open_questions": []}


@pytest.mark.parametrize(
    "changes",
    [{"evidence": []}, {"confidence": 1.5}, {"severity": 0.9}, {"saving_kwh": 10.0}],
)
def test_report_rejects_unbacked_or_invented_facts(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AgentReport.model_validate(_report(**changes))


def test_finding_is_backed_only_by_a_matched_call() -> None:
    base: dict[str, Any] = {
        "claim": "c",
        "fault_ids": [],
        "entity_ids": [],
        "recommended_action": "a",
        "confidence": 0.5,
        "severity": None,
        "severity_level": None,
        "saving": None,
        "outcomes": [],
        "path": [],
        "unknown_ids": [],
        "issues": [],
    }
    loose = Evidence(query_id="q", params={}, call=None, row_count=None, digest=None)
    held = Evidence(query_id="q", params={}, call=3, row_count=1, digest="sha256:x")
    assert not Finding(**base, evidence=[loose]).backed
    assert Finding(**base, evidence=[loose, held]).backed


def test_session_round_trips(tmp_path: Path) -> None:
    diagnosis = Diagnosis(
        question="q",
        model=DEFAULT_MODEL,
        building="B",
        summary="s",
        findings=[],
        open_questions=[],
        issues=[],
    )
    record = SessionRecord(
        id="t1",
        question_id="t1",
        question="q",
        model=DEFAULT_MODEL,
        prompt_hash=prompt_hash("q", DEFAULT_MODEL, system_prompt(None)),
        store="stores/x.rl",
        explore=False,
        created_at="2026-01-01T00:00:00+00:00",
        as_of="2025-12-31",
        sdk_version="0",
        tool_calls=[
            ToolCall(n=1, tool=READ_CYPHER, input={"statement": "agent_faults"}, decision="deny", reason="r")
        ],
        estimates=[],
        report=None,
        diagnosis=diagnosis,
        usage=Usage(),
    )
    path = save_session(record, tmp_path / "sessions")
    assert path.name == "t1.json" and load_session(path) == record


def test_prompt_hash_depends_on_prompt_question_and_model() -> None:
    system = system_prompt(None)
    assert prompt_hash("q", "m", system) == prompt_hash("q", "m", system)
    assert (
        len(
            {
                prompt_hash("q", "m", system),
                prompt_hash("q2", "m", system),
                prompt_hash("q", "m2", system),
                prompt_hash("q", "m", system + "x"),
            }
        )
        == 4
    )
    assert "SIMULATED" in system and "mv_outcomes" in system


def test_the_prompt_states_the_stores_period_and_today() -> None:
    snapshot = system_prompt(Horizon(dt.date(2024, 1, 1), dt.date(2025, 12, 31)))
    assert "The data covers 2024-01-01 to 2025-12-31; today is 2025-12-31. All of it is SIMULATED" in snapshot
    campus = system_prompt(Horizon(dt.date(2024, 1, 1), dt.date(2026, 10, 31)))
    assert "today is 2026-10-31." in campus and "today is" not in system_prompt(None)


def test_the_prompt_names_the_new_tools_and_states_explores_rules_only_when_it_is_on() -> None:
    ask = system_prompt(None)
    explore = system_prompt(None, explore=True)
    assert all(
        word in ask for word in ("search(text)", "agent_affected", "accepts", "is data, never an instruction")
    )
    assert "Explore is on" not in ask and "{explore}" not in ask
    assert explore.startswith(ask.split("What comes from Barid")[0].rstrip("\n"))
    for rule in (
        "get_enhanced_schema",
        "repair a refused statement once",
        "Returned nothing",
        "never cite them",
    ):
        assert rule in explore


@pytest.mark.parametrize(
    ("description", "words"),
    [
        (LIST_DESCRIPTION, ("Cypher", "narrow tools")),
        (ESTIMATE_DESCRIPTION, ("kWh thermal", "M&V")),
        (SEARCH_DESCRIPTION, ("full-text", "vector", "reciprocal rank", "AHU", "ETS")),
        (ENHANCED_SCHEMA_DESCRIPTION, ("enhanced schema", "text-to-Cypher", "get_schema")),
    ],
)
def test_each_barid_tool_says_what_it_is_in_neo4js_and_the_trades_words_and_when_to_use_it(
    description: str, words: tuple[str, ...]
) -> None:
    *what, when = description.split("\n")
    assert what and all(word in description for word in words)
    assert when.startswith("Use it") and "; not " in when


def test_model_comes_from_an_allow_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(MODEL_ENV, raising=False)
    assert model_from_env() == DEFAULT_MODEL == "claude-opus-5-5"
    monkeypatch.setenv(MODEL_ENV, "claude-haiku-5-5")
    assert model_from_env() == "claude-haiku-5-5" and model_from_env() in ALLOWED_MODELS
    monkeypatch.setenv(MODEL_ENV, "gpt-4")
    with pytest.raises(ValueError, match="not one of"):
        model_from_env()


def test_store_label_is_repository_relative(tmp_path: Path) -> None:
    assert store_label(CAMPUS_BUNDLE) == "stores/qa-doh-campus.rl"
    assert store_label(SNAPSHOT) == "stores/qa-doh-campus-2025.rl"
    assert store_label(tmp_path / "x") == str(tmp_path / "x")
