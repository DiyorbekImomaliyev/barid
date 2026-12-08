"""Explore: the enhanced schema, Relate's EXPLAIN as the first guard, one bounded repair, and
"returned nothing" for an empty result. No model is called; EXPLAIN plans and never runs."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import relate
import yaml

from barid.agent.eval import load_questions
from barid.agent.explore import NOTHING, REPAIRS, Explorer, explain, refusal, result_text
from barid.agent.guard import ENHANCED_SCHEMA, READ_CYPHER, Guard
from barid.agent.runner import run_session
from barid.agent.session import load_session
from barid.agent.settings import SESSIONS, AgentSettings
from barid.agent.tools import EXAMPLE_THRESHOLD, EXAMPLES, Toolbox, similar_queries
from barid.catalog import Catalog

AHU_IDS = "MATCH (a:AHU) RETURN a.id AS id ORDER BY id LIMIT 3"
WRONG_DIRECTION = "MATCH (v:VAV)-[:FEEDS]->(a:AHU) RETURN a.id AS id LIMIT 5"
GOLDEN_HOTEL = Path(__file__).resolve().parents[2] / "src" / "barid" / "agent" / "golden_hotel.yaml"


def _plan(db: relate.Connection, statement: str, params: dict[str, Any] | None = None) -> str | None:
    return explain(db, statement, params or {}).problem


# --- Guard 1: Relate's EXPLAIN on the campus store ------------------------------------------------


@pytest.mark.parametrize(
    ("statement", "says"),
    [
        ("MATCH (a:AirHandler) RETURN a.id LIMIT 1", "01N50"),
        ("MATCH (a:AHU)-[:SUPPLIES]->(v:VAV) RETURN v.id LIMIT 1", "01N51"),
        ("MATCH (a:AHU) RETURN a.colour LIMIT 1", "01N52"),
        ("MATCH (a:AHU {id: $ahu}) RETURN a.id", "01N60"),
        ("MATCH (a:AHU RETURN a", "could not plan it"),
        ("MATCH (a:AHU) RETURN a.id; MATCH (v:VAV) DETACH DELETE v", "could not plan it"),
        ("CREATE (a:AHU {id: 'X'})", "query type 'w' (a write)"),
        ("MATCH (a:AHU) CALL (a) { SET a.flag = true } RETURN a.id", "query type 'rw'"),
        ("MATCH (a:AHU) FOREACH (x IN [1] | SET a.flag = x) RETURN a.id", "query type 'rw'"),
        ("MATCH (a:AHU) /* only a read */ SET a.flag = 1 RETURN a.id", "query type 'rw'"),
        ("CREATE INDEX ahu_name FOR (a:AHU) ON (a.name)", "query type 's' (a schema change)"),
        ("MATCH (a:AHU), (v:VAV) RETURN count(*) AS n", "03N90"),
    ],
)
def test_explain_refuses_with_relates_own_words(
    bundle_db: relate.Connection, statement: str, says: str
) -> None:
    problem = _plan(bundle_db, statement)
    assert problem is not None
    assert says in problem


def test_a_plain_read_and_a_wrong_direction_both_plan_clean(bundle_db: relate.Connection) -> None:
    """Relate 1.4 gives no warning for a relationship written backwards: only the empty result shows it."""
    assert _plan(bundle_db, AHU_IDS) is None
    assert _plan(bundle_db, WRONG_DIRECTION) is None
    assert bundle_db.execute(WRONG_DIRECTION).fetchall() == []


# --- Guard 2: the text ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("statement", "says"),
    [
        ("", "empty"),
        ("LOAD CSV FROM 'file:///etc/passwd' AS row RETURN row", "LOAD CSV"),
        ("CALL apoc.load.json('https://example.org/x') YIELD value RETURN value", "allow-list"),
        ("CALL dbms.listConfig() YIELD name RETURN name", "allow-list"),
        ("MATCH (a:AHU) RETURN apoc.text.join([a.id], ',') AS s", "not a built-in function"),
        ("MATCH (j:Judgment) RETURN j.id", "judgments"),
        ("MATCH p = (a:AHU)-[*]->(b) RETURN count(p) AS n", "no upper bound"),
        ("MATCH (a:AHU)-[:FEEDS*2..]->(b) RETURN b.id LIMIT 1", "no upper bound"),
        ("MATCH (a:AHU) (()-[:FEEDS]->()){1,} (b) RETURN b.id LIMIT 1", "no upper bound"),
        ("MATCH (a:AHU) (()-[:FEEDS]->())+ (b) RETURN b.id LIMIT 1", "no upper bound"),
    ],
)
def test_the_text_guard_refuses(statement: str, says: str) -> None:
    problem = refusal(statement)
    assert problem is not None
    assert says in problem


@pytest.mark.parametrize(
    "statement",
    [
        AHU_IDS,
        "CALL db.labels() YIELD label RETURN label",
        "MATCH (d:DayProfile) RETURN duration.inDays(date('2025-01-01'), d.day).days AS n LIMIT 1",
        "MATCH (r:Room) WHERE r.name = 'CALL apoc.x() LOAD CSV' RETURN r.id // CALL dbms.x()",
        "MATCH (a:AHU)-[:FEEDS*1..2]->(b) RETURN b.id AS id LIMIT 3",
        "MATCH (a:AHU) (()-[:FEEDS]->()){1,6} (b) RETURN b.id AS id LIMIT 3",
        "MATCH (d:DayProfile) RETURN (d.kwh + 1) * 2 AS x LIMIT 1",
    ],
)
def test_the_text_guard_lets_reads_and_allowed_names_through(statement: str) -> None:
    assert refusal(statement) is None


# --- The bounded repair loop ----------------------------------------------------------------------


@pytest.fixture
def explore_guard(catalog: Catalog) -> Guard:
    return Guard(catalog, explore=True)


def _vet(guard: Guard, explorer: Explorer, statement: str) -> tuple[bool, str]:
    tool_input = {"statement": statement, "parameters": {}}
    decision = explorer.vet(guard.decide(READ_CYPHER, tool_input), tool_input)
    return decision.allow, decision.reason


def test_one_repair_then_explore_closes(explore_guard: Guard, bundle_db: relate.Connection) -> None:
    explorer = Explorer(bundle_db)
    assert REPAIRS == 1
    allowed, reason = _vet(explore_guard, explorer, "MATCH (a:AirHandler) RETURN a.id LIMIT 1")
    assert not allowed
    assert "01N50" in reason
    assert "You may repair it once" in reason
    allowed, reason = _vet(explore_guard, explorer, "MATCH (a:AirHandlingUnit) RETURN a.id LIMIT 1")
    assert not allowed
    assert "Explore is now closed for this session" in reason
    allowed, reason = _vet(explore_guard, explorer, AHU_IDS)
    assert not allowed
    assert "Explore is closed" in reason
    assert explorer.statements == []


def test_a_good_repair_resets_the_count_and_is_kept(
    explore_guard: Guard, bundle_db: relate.Connection
) -> None:
    explorer = Explorer(bundle_db)
    assert not _vet(explore_guard, explorer, "MATCH (a:AirHandler) RETURN a.id LIMIT 1")[0]
    assert _vet(explore_guard, explorer, AHU_IDS)[0]
    assert explorer.refused == 0
    # A new mistake after a success gets its own repair.
    allowed, reason = _vet(explore_guard, explorer, "MATCH (a:AHU) RETURN a.colour LIMIT 1")
    assert not allowed
    assert "repair it once" in reason
    assert _vet(explore_guard, explorer, WRONG_DIRECTION)[0]
    assert explorer.statements == [AHU_IDS, WRONG_DIRECTION]


def test_catalogue_queries_still_run_after_explore_closes(
    explore_guard: Guard, bundle_db: relate.Connection
) -> None:
    explorer = Explorer(bundle_db, closed=True)
    tool_input = {"statement": "mv_outcomes", "parameters": {"limit": 5}}
    decision = explorer.vet(explore_guard.decide(READ_CYPHER, tool_input), tool_input)
    assert decision.allow
    assert decision.query_id == "mv_outcomes"


# --- "Returned nothing" is not an answer -----------------------------------------------------------


def _content(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"type": "text", "text": json.dumps(payload)}]


def test_zero_rows_come_back_as_returned_nothing_with_what_was_asked() -> None:
    text = json.loads(
        result_text(
            "MATCH (v:VAV {id: $vav})-[:FEEDS]->(a:AHU) RETURN a.id",
            {"vav": "LH-L1-Z1-VAV", "unused": 1},
            _content({"columns": ["a.id"], "rows": [], "error": None}),
        )
    )
    assert text["explore"].startswith(NOTHING)
    assert "not an answer" in text["explore"]
    assert text["row_count"] == 0
    assert text["statement"].startswith("MATCH (v:VAV")
    assert text["parameters"] == {"vav": "LH-L1-Z1-VAV"}


def test_rows_are_marked_as_explore_and_warnings_passed_on() -> None:
    content = _content(
        {
            "columns": ["id"],
            "rows": [{"id": "LH-AHU-1"}],
            "error": None,
            "notifications": [{"gql_status": "01N52", "title": "Unknown property key"}],
        }
    )
    text = json.loads(result_text(AHU_IDS, {}, content))
    assert text["explore"].startswith("Explore rows: evidence for the conversation, not a finding")
    assert "01N52" in text["explore"]
    assert text["rows"] == [{"id": "LH-AHU-1"}]


def test_an_engine_error_is_passed_on_as_a_refusal() -> None:
    text = json.loads(result_text(AHU_IDS, {}, [{"type": "text", "text": "Error: 42N06 invalid syntax"}]))
    assert text["explore"] == "Relate refused the statement."
    assert "42N06" in text["error"]


def test_a_session_shows_the_refusal_the_repair_and_returned_nothing(
    bundle: Path, bundle_db: relate.Connection, catalog: Catalog, scripted: Callable[..., Any]
) -> None:
    steps = [
        (READ_CYPHER, {"statement": "MATCH (a:AirHandler) RETURN a.id LIMIT 1", "parameters": {}}),
        (READ_CYPHER, {"statement": AHU_IDS, "parameters": {}}),
        (READ_CYPHER, {"statement": WRONG_DIRECTION, "parameters": {}}),
    ]
    model = scripted(steps, None)
    record = asyncio.run(
        run_session(
            "Which AHUs are there?",
            store=bundle,
            db=bundle_db,
            catalog=catalog,
            settings=AgentSettings(explore=True),
            backend=model,
        )
    )
    assert [c.decision for c in record.tool_calls] == ["deny", "allow", "allow"]
    assert "01N50" in record.tool_calls[0].reason
    assert [c.statement for c in record.tool_calls] == [s[1]["statement"] for s in steps]
    shown = [json.loads(out["hookSpecificOutput"]["updatedMCPToolOutput"][0]["text"]) for out in model.seen]
    assert shown[0]["explore"].startswith("Explore rows")
    assert shown[0]["statement"] == AHU_IDS
    assert shown[1]["explore"].startswith(NOTHING)
    assert shown[1]["statement"] == WRONG_DIRECTION


# --- The enhanced schema ---------------------------------------------------------------------------


def test_the_enhanced_schema_gives_stored_values_and_similar_examples(
    bundle_db: relate.Connection, catalog: Catalog
) -> None:
    box = Toolbox(db=bundle_db, guard=Guard(catalog, explore=True))
    text, is_error = box.call(
        ENHANCED_SCHEMA, {"question": "Is the energy transfer station delta T too low?"}
    )
    assert not is_error
    schema = json.loads(text)
    values = {(v["label"], v["property"]): v["values"] for v in schema["values"]}
    assert values["Fault", "status"] == ["open", "resolved"]
    assert "ets_low_delta_t" in values["Rule", "id"]
    assert "term" in values["DayProfile", "day_type"]
    examples = schema["examples"]
    assert 1 <= len(examples) <= EXAMPLES
    assert examples[0]["id"] == "agent_ets_capacity"
    assert examples[0]["statement"] == catalog.get("agent_ets_capacity").statement


def test_a_question_like_no_entry_gets_no_examples(bundle_db: relate.Connection, catalog: Catalog) -> None:
    box = Toolbox(db=bundle_db, guard=Guard(catalog, explore=True))
    assert box.enhanced_schema("zzz qqq xyzzy")["examples"] == []


def _golden_questions() -> list[tuple[str, set[str]]]:
    """The twelve golden questions and the catalogue entries that answer them: the six campus ones
    with what their recorded sessions read, the six hotel ones with their expected calls."""
    asked = {q.id: q.question for q in load_questions()}
    golden: list[tuple[str, set[str]]] = []
    for path in sorted(SESSIONS.glob("*.json")):
        if path.stem not in asked:  # a session beyond the six evaluation questions
            continue
        record = load_session(path)
        used = {c.query_id for c in record.tool_calls if c.query_id and c.decision == "allow"}
        golden.append((asked[str(record.question_id)], used))
    for q in yaml.safe_load(GOLDEN_HOTEL.read_text()):
        golden.append((q["question"], {c["query"] for c in q["calls"] if c["tool"] == "read_cypher"}))
    return golden


def test_the_example_threshold_is_set_on_the_golden_questions(catalog: Catalog) -> None:
    """At 0.20, 9 of the 12 questions are shown an entry that answers them (12 of 31 examples shown);
    from 0.15 to 0.22 that barely moves, and at 0.25 it falls to 6 of 12."""
    golden = _golden_questions()
    assert len(golden) == 12
    queries = Guard(catalog).queries
    hits = sum(bool({q.id for q, _ in similar_queries(queries, text)} & used) for text, used in golden)
    assert EXAMPLE_THRESHOLD == 0.2
    assert hits >= 9


def test_explore_rows_get_the_same_cut_as_catalogue_rows() -> None:
    from barid.agent.session import FIELD_CHARS, MODEL_ROWS_CHARS, result_facts  # noqa: PLC0415

    rows = [{"n": i, "text": "x" * 30_000} for i in range(6)] + [{"n": 6, "text": "short"}]
    content = [{"type": "text", "text": json.dumps({"columns": ["n", "text"], "rows": rows})}]
    explored = json.loads(result_text("MATCH (n) RETURN n.id AS n, n.text AS text LIMIT 10", {}, content))
    catalogue = json.loads(str(result_facts(READ_CYPHER, content).model_text))
    assert explored["row_count"] == catalogue["row_count"] == len(rows)
    assert explored["rows"] == catalogue["rows"]
    assert len(explored["rows"][0]["text"]) < FIELD_CHARS + 40
    big = [{"n": i, "text": "y" * 900} for i in range(100)]
    content = [{"type": "text", "text": json.dumps({"columns": ["n", "text"], "rows": big})}]
    explored = json.loads(result_text("MATCH (n) RETURN n.id AS n LIMIT 100", {}, content))
    assert "rows_left_out" in explored and len(explored["rows"]) < len(big)
    assert len(json.dumps(explored)) <= MODEL_ROWS_CHARS


def test_explore_plans_on_a_read_only_connection_never_the_harness_writer(
    tmp_path: Path,
    catalog: Catalog,
    ledger_graph: str,
    scripted: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import barid.agent.runner as runner_module  # noqa: PLC0415
    from barid.agent.explore import planner  # noqa: PLC0415
    from barid.store import open_store  # noqa: PLC0415

    store = tmp_path / "writer"
    harness = open_store(store)
    harness.execute(ledger_graph).consume()
    opened: list[relate.Connection] = []

    def spy(path: Path) -> relate.Connection:
        connection = planner(path)
        with pytest.raises(relate.Error, match="WriteOnReadOnly"):
            connection.execute("CREATE (:Probe {id: 'p'})").consume()
        opened.append(connection)
        return connection

    monkeypatch.setattr(runner_module, "planner", spy)
    hidden = "MATCH (a:AHU) CALL (a) { SET a.flag = true } RETURN a.id AS id"
    plain = "CREATE (a:AHU {id: 'X'}) RETURN a.id AS id"
    steps = [(READ_CYPHER, {"statement": s, "parameters": {}}) for s in (hidden, plain)]
    try:
        record = asyncio.run(
            run_session(
                "Which AHUs are there?",
                store=store,
                db=harness,
                catalog=catalog,
                settings=AgentSettings(explore=True),
                backend=scripted(steps, None),
            )
        )
        assert len(opened) == 1 and opened[0] is not harness
        assert [c.decision for c in record.tool_calls] == ["deny", "deny"]
        assert all("Explore runs reads only" in c.reason for c in record.tool_calls)
        rows = harness.execute("MATCH (a:AHU) RETURN a.id AS id, a.flag AS flag ORDER BY id").fetchall()
        assert [dict(r) for r in rows] == [{"id": "A1", "flag": None}]
    finally:
        harness.close()
