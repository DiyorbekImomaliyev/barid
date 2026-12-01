"""The catalogue guard: what the agent may run, and what a denial tells it."""

from __future__ import annotations

from pathlib import Path

import pytest

from barid.agent.guard import (
    BOUNDS,
    ENHANCED_SCHEMA,
    ESTIMATE_SAVING,
    GET_SCHEMA,
    LIST_QUERIES,
    READ_CYPHER,
    SEARCH,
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


def test_every_query_the_agent_may_call_types_every_parameter(catalog: Catalog) -> None:
    """The guard checks each argument against its declared type, so no agent entry may leave one out."""
    untyped = {
        q.id: sorted(set(q.params) - set(q.types))
        for q in agent_queries(catalog).values()
        if set(q.params) - set(q.types)
    }
    assert untyped == {}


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
    day = "ENG-M-CHW:2024-09-06"
    assert check_params(query, {"day": day, "k": 51}) == ["k must be an integer from 1 to 50; got 51"]
    assert check_params(query, {"day": day, "k": 5}) == []


SPECS = """// ---
// id: agent_typed
// title: Every parameter kind
// description: A fixture with one parameter of each kind.
// params:
//   name:
//     type: string
//     pattern: ^[A-Z]+-
//     description: An id.
//   state:
//     type: string?
//     values: [open, resolved]
//     description: A state, or null.
//   day:
//     type: date
//     description: A local day.
//   count:
//     type: int
//     range: [1, 10]
//     description: A count.
//   share:
//     type: number?
//     range: [0, 1]
//     unit: fraction
//     description: A share.
//   ids:
//     type: strings
//     description: Some ids.
//   shape:
//     type: numbers
//     description: A vector.
// ---
RETURN $name AS name, $state AS state, $day AS day, $count AS count, $share AS share,
       $ids AS ids, $shape AS shape
LIMIT 1
"""
GOOD_ARGS = {
    "name": "ENG-AHU-1",
    "state": None,
    "day": "2025-03-01",
    "count": 3,
    "share": 0.5,
    "ids": ["a", "b"],
    "shape": [1, 2.5],
}


@pytest.fixture
def typed(tmp_path: Path) -> Guard:
    (tmp_path / "catalog").mkdir()
    (tmp_path / "catalog" / "agent_typed.cypher").write_text(SPECS, encoding="utf-8")
    return Guard(Catalog.load(tmp_path))


def test_arguments_of_the_declared_types_pass(typed: Guard) -> None:
    decision = typed.decide(READ_CYPHER, {"statement": "agent_typed", "parameters": GOOD_ARGS})
    assert decision.allow and decision.params == GOOD_ARGS


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("name", 7, "name must be a string matching ^[A-Z]+-; got 7"),
        ("name", "eng-ahu-1", 'name must be a string matching ^[A-Z]+-; got "eng-ahu-1"'),
        ("name", None, "name must not be null: pass a string matching ^[A-Z]+-"),
        ("state", "opened", "state must be one of 'open', 'resolved', or null; got \"opened\""),
        ("day", "2025-02-30", 'day must be a local date YYYY-MM-DD; got "2025-02-30"'),
        ("day", "2025-03-01T00:00:00", "day must be a local date YYYY-MM-DD"),
        ("day", "1 March 2025", "day must be a local date YYYY-MM-DD"),
        ("count", 2.5, "count must be an integer from 1 to 10; got 2.5"),
        ("count", "3", 'count must be an integer from 1 to 10; got "3"'),
        ("count", True, "count must be an integer from 1 to 10; got true"),
        ("count", 11, "count must be an integer from 1 to 10; got 11"),
        ("share", 1.5, "share must be a number from 0 to 1, in fraction, or null; got 1.5"),
        ("share", float("nan"), "share must be a number"),
        ("ids", "a", 'ids must be a list of strings; got "a"'),
        ("ids", ["a", 1], 'ids must be a list of strings; got ["a", 1]'),
        ("shape", [1, "2"], "shape must be a list of numbers"),
    ],
)
def test_a_mistyped_argument_is_refused_before_relate_with_the_declaration(
    typed: Guard, name: str, value: object, message: str
) -> None:
    decision = typed.decide(
        READ_CYPHER, {"statement": "agent_typed", "parameters": {**GOOD_ARGS, name: value}}
    )
    assert not decision.allow and decision.updated_input is None
    assert message in decision.reason
    assert (
        "Declared parameters: name: An id (a string matching ^[A-Z]+-); state: A state, or null ("
        in decision.reason
    )


def test_every_problem_is_named_at_once(typed: Guard) -> None:
    decision = typed.decide(
        READ_CYPHER, {"statement": "agent_typed", "parameters": {**GOOD_ARGS, "count": 0, "day": "today"}}
    )
    assert "day must be" in decision.reason and "count must be" in decision.reason


def test_catalogue_types_refuse_a_wrong_status_and_a_wrong_day(guard: Guard) -> None:
    wrong = guard.decide(
        READ_CYPHER, {"statement": "agent_faults", "parameters": {**FAULTS, "status": "active"}}
    )
    assert not wrong.allow
    assert "status must be one of 'open', 'resolved', or null; got \"active\"" in wrong.reason
    day = guard.decide(
        READ_CYPHER, {"statement": "agent_faults", "parameters": {**FAULTS, "since": "2025-13-01"}}
    )
    assert not day.allow and "since must be a local date YYYY-MM-DD, or null" in day.reason


def test_a_made_up_fault_id_is_refused_by_its_pattern(guard: Guard) -> None:
    decision = guard.decide(
        READ_CYPHER, {"statement": "agent_fault_detail", "parameters": {"fault": "F-000"}}
    )
    assert not decision.allow and "fault must be a string matching" in decision.reason


@pytest.mark.parametrize(
    ("text", "sent"),
    [
        ('"valve leak" (ahu)', "valve leak ahu"),
        ("wal^3 tests^x", "wal^3 tests x"),
        ("overcool* AND note:ramadan", "overcool* AND note:ramadan"),
        ("damper\\ stuck'", "damper stuck"),
    ],
)
def test_full_text_input_loses_what_the_parser_rejects(guard: Guard, text: str, sent: str) -> None:
    params = {"text": text, "building": None, "status": None, "limit": 10}
    decision = guard.decide(READ_CYPHER, {"statement": "fdd_fault_search", "parameters": params})
    assert decision.allow and decision.updated_input is not None
    assert decision.updated_input["parameters"]["text"] == sent
    assert decision.params == {**params, "text": sent}


def test_typed_bounds_stay_inside_the_guards_caps(catalog: Catalog) -> None:
    for query in catalog:
        for name, largest in BOUNDS.items():
            spec = query.types.get(name)
            if spec is not None:
                assert spec.range is not None and 1 <= spec.range[0] <= spec.range[1] <= largest, query.id


def test_parameters_must_be_an_object(guard: Guard) -> None:
    decision = guard.decide(READ_CYPHER, {"statement": "agent_faults", "parameters": [1, 2]})
    assert not decision.allow and "JSON object" in decision.reason


def test_barid_tools_schema_and_structured_output_are_allowed(guard: Guard) -> None:
    for tool in (GET_SCHEMA, LIST_QUERIES, ESTIMATE_SAVING, SEARCH, ENHANCED_SCHEMA, STRUCTURED_OUTPUT):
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
