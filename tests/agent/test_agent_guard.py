"""The catalogue guard: what the agent may run, and what a denial tells it."""

from __future__ import annotations

import pytest

from barid.agent.guard import (
    ESTIMATE_SAVING,
    GET_SCHEMA,
    LIST_QUERIES,
    READ_CYPHER,
    STRUCTURED_OUTPUT,
    Guard,
    agent_queries,
    check_params,
    reads_judgments,
    short_name,
)
from barid.catalog import Catalog

FAULTS = {"building": None, "rule": None, "status": "open", "since": None, "until": None, "limit": 20}


@pytest.fixture
def guard(catalog: Catalog) -> Guard:
    return Guard(catalog)


def test_scope_is_twin_and_mv_queries_that_do_not_read_judgments(catalog: Catalog) -> None:
    scope = agent_queries(catalog)
    assert {
        "agent_faults",
        "agent_fault_detail",
        "fdd_blast_radius",
        "fdd_fault_search",
        "mv_outcomes",
    } <= set(scope)
    for excluded in (
        "agent_fault_severity",  # harness only
        "agent_entity_lookup",
        "agent_saving_days",
        "agent_ledger_accuracy",  # reads Judgment
        "agent_judgment_trace",
        "fdd_open_faults",
        "fdd_fault_context",
        "mv_unverified_interventions",
        "fl_similar_clients",  # another store
    ):
        assert excluded not in scope
    assert all(q.kind == "catalog" for q in scope.values())


def test_reads_judgments_matches_labels_and_relationship_types() -> None:
    assert reads_judgments("MATCH (j:Judgment) RETURN j LIMIT 1")
    assert reads_judgments("MATCH (a)-[:ON|EVIDENCED_BY]->(b) RETURN a LIMIT 1")
    assert reads_judgments("MATCH (q: `QueryRun`) RETURN q LIMIT 1")
    assert not reads_judgments("MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome) RETURN o LIMIT 1")
    assert not reads_judgments("MATCH (f:Fault) WHERE f.note = 'Judgment' RETURN f LIMIT 1")


def test_a_catalogue_id_is_rewritten_to_its_statement(guard: Guard, catalog: Catalog) -> None:
    decision = guard.decide(READ_CYPHER, {"statement": "agent_faults", "parameters": FAULTS})
    assert decision.allow and decision.query_id == "agent_faults"
    assert decision.updated_input == {
        "statement": catalog.get("agent_faults").statement,
        "parameters": FAULTS,
        "timeout_seconds": 10,
    }
    assert decision.fingerprint == catalog.get("agent_faults").fingerprint


def test_exact_catalogue_text_runs_with_the_budget(guard: Guard, catalog: Catalog) -> None:
    text = "  " + catalog.get("agent_calendar").statement.replace("\n", "\n   ") + " ;"
    decision = guard.decide(
        READ_CYPHER, {"statement": text, "parameters": {"since": "2025-03-01", "until": "2025-03-31"}}
    )
    assert decision.allow and decision.query_id == "agent_calendar"
    assert decision.updated_input == {
        "statement": catalog.get("agent_calendar").statement,
        "parameters": {"since": "2025-03-01", "until": "2025-03-31"},
        "timeout_seconds": 10,
    }


def test_free_cypher_is_denied_with_close_catalogue_ids(guard: Guard) -> None:
    decision = guard.decide(
        READ_CYPHER, {"statement": "MATCH (f:Fault) RETURN f.id LIMIT 5", "parameters": {}}
    )
    assert not decision.allow
    assert "only runs catalogue queries" in decision.reason and "list_queries" in decision.reason
    assert len(guard.close_ids("MATCH (f:Fault) RETURN f.id LIMIT 5")) == 3


def test_a_misspelt_id_suggests_the_right_one(guard: Guard) -> None:
    decision = guard.decide(READ_CYPHER, {"statement": "agent_falts", "parameters": {}})
    assert not decision.allow and "'agent_faults'" in decision.reason


@pytest.mark.parametrize("by", ["id", "text"])
def test_harness_entries_are_reserved(guard: Guard, catalog: Catalog, by: str) -> None:
    query = catalog.get("agent_fault_severity")
    statement = query.id if by == "id" else query.statement
    decision = guard.decide(READ_CYPHER, {"statement": statement, "parameters": {"ids": ["x"]}})
    assert not decision.allow and "for Barid's own code" in decision.reason


def test_judgment_reading_entries_are_reserved(guard: Guard) -> None:
    decision = guard.decide(READ_CYPHER, {"statement": "fdd_open_faults", "parameters": {}})
    assert not decision.allow and "fdd_open_faults" in decision.reason


@pytest.mark.parametrize(
    ("params", "problem"),
    [
        ({"building": None}, "missing parameters"),
        ({**FAULTS, "extra": 1}, "unexpected parameters ['extra']"),
        ({**FAULTS, "limit": 0}, "limit must be an integer from 1 to 500"),
        ({**FAULTS, "limit": 501}, "limit must be an integer from 1 to 500"),
        ({**FAULTS, "limit": "20"}, "limit must be an integer"),
        ({**FAULTS, "limit": True}, "limit must be an integer"),
    ],
)
def test_parameters_must_match_the_declaration(guard: Guard, params: dict[str, object], problem: str) -> None:
    decision = guard.decide(READ_CYPHER, {"statement": "agent_faults", "parameters": params})
    assert not decision.allow and problem in decision.reason
    assert "Declared parameters: building:" in decision.reason


def test_similar_days_bounds_k(catalog: Catalog) -> None:
    query = catalog.get("agent_similar_days")
    assert check_params(query, {"day": "x", "k": 51}) == ["k must be an integer from 1 to 50"]
    assert check_params(query, {"day": "x", "k": 5}) == []


def test_parameters_must_be_an_object(guard: Guard) -> None:
    decision = guard.decide(READ_CYPHER, {"statement": "agent_faults", "parameters": [1, 2]})
    assert not decision.allow and "JSON object" in decision.reason


def test_barid_tools_schema_and_structured_output_are_allowed(guard: Guard) -> None:
    for tool in (GET_SCHEMA, LIST_QUERIES, ESTIMATE_SAVING, STRUCTURED_OUTPUT):
        assert guard.decide(tool, {}).allow


@pytest.mark.parametrize("tool", ["Bash", "Read", "WebFetch", "mcp__relate__write_cypher", "mcp__other__x"])
def test_anything_else_is_denied(guard: Guard, tool: str) -> None:
    decision = guard.decide(tool, {})
    assert not decision.allow and "read_cypher" in decision.reason


def test_explore_mode_allows_free_statements_but_still_checks_catalogue_params(catalog: Catalog) -> None:
    explore = Guard(catalog, explore=True)
    free = explore.decide(READ_CYPHER, {"statement": "MATCH (f:Fault) RETURN f.id LIMIT 5"})
    assert free.allow and free.explore and free.query_id is None
    assert not explore.decide(READ_CYPHER, {"statement": "agent_faults", "parameters": {}}).allow
    assert not explore.decide(
        READ_CYPHER, {"statement": "agent_fault_severity", "parameters": {"ids": []}}
    ).allow


def test_short_name() -> None:
    assert short_name(READ_CYPHER) == "read_cypher" and short_name("StructuredOutput") == "StructuredOutput"
