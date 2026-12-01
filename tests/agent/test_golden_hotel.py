"""The six hotel golden questions: their calls pass the guard and the graph gives the stated answers.

Checked against stores/qa-doh-hotel.rl with no model: each expected call is decided by the guard
and run as a session would run it (a catalogue query through ``barid.store.run``, Barid's own
tools through the toolbox), and its rows must say what src/barid/agent/golden_hotel.yaml says.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
import yaml

from barid.agent.guard import ESTIMATE_SAVING, READ_CYPHER, SEARCH, Guard
from barid.agent.tools import Toolbox
from barid.catalog import Catalog
from barid.store import run

REPO = Path(__file__).resolve().parents[2]
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"
GOLDEN = REPO / "src" / "barid" / "agent" / "golden_hotel.yaml"
TOOLS = {"read_cypher": READ_CYPHER, "search": SEARCH, "estimate_saving": ESTIMATE_SAVING}


def golden() -> list[dict[str, Any]]:
    return yaml.safe_load(GOLDEN.read_text())


@pytest.fixture(scope="module")
def box() -> Iterator[Toolbox]:
    if not HOTEL.exists():
        pytest.skip("hotel store not built")
    db = relate.connect(str(HOTEL), read_only=True)
    yield Toolbox(db=db, guard=Guard(Catalog.load(REPO / "queries")))
    db.close()


def _resolve(value: Any, results: list[list[dict[str, Any]]]) -> Any:
    if isinstance(value, dict) and "rows_of" in value:
        return [row[value["column"]] for row in results[value["rows_of"]]]
    return value


def call(box: Toolbox, spec: dict[str, Any], results: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Decide and run one expected call; its result as rows."""
    tool = TOOLS[spec["tool"]]
    if tool == READ_CYPHER:
        params = {k: _resolve(v, results) for k, v in spec["parameters"].items()}
        decision = box.guard.decide(tool, {"statement": spec["query"], "parameters": params})
        assert decision.allow, decision.reason
        assert decision.query_id == spec["query"]
        return [dict(r) for r in run(box.db, box.guard.queries[spec["query"]], decision.params)]
    assert box.guard.decide(tool, spec["arguments"]).allow
    text, is_error = box.call(tool, spec["arguments"])
    assert not is_error, text
    payload = json.loads(text)
    return payload["hits"] if tool == SEARCH else [payload]


def _same(actual: Any, expected: Any) -> bool:
    if isinstance(expected, float) and isinstance(actual, (int, float)):
        return abs(actual - expected) < 1e-9
    return str(actual) == str(expected) if expected is not None and actual is not None else actual is expected


def check(rows: list[dict[str, Any]], expect: dict[str, Any]) -> list[str]:
    """What in ``rows`` differs from ``expect``; empty when the graph says what the file says."""
    problems: list[str] = []
    if "rows" in expect and len(rows) != expect["rows"]:
        problems.append(f"{len(rows)} rows, not {expect['rows']}")
    if len(rows) < expect.get("min_rows", 0):
        problems.append(f"{len(rows)} rows, fewer than {expect['min_rows']}")
    for column, value in (expect.get("every") or {}).items():
        if not all(_same(r.get(column), value) for r in rows):
            problems.append(f"not every {column} is {value!r}")
    for column, values in (expect.get("includes") or {}).items():
        found = {str(r.get(column)) for r in rows}
        problems.extend(f"no {column} {v!r}" for v in values if str(v) not in found)
    for column, value in (expect.get("first") or {}).items():
        if not rows or not _same(rows[0].get(column), value):
            problems.append(f"first {column} is {rows[0].get(column) if rows else None!r}, not {value!r}")
    for where in expect.get("where") or []:
        matched = [r for r in rows if all(_same(r.get(k), v) for k, v in where["match"].items())]
        if "count" in where and len(matched) != where["count"]:
            problems.append(f"{len(matched)} rows match {where['match']}, not {where['count']}")
        if not matched:
            problems.append(f"no row matches {where['match']}")
        for column, value in (where.get("has") or {}).items():
            if not all(_same(r.get(column), value) for r in matched):
                problems.append(f"{where['match']}: {column} is not {value!r}")
    return problems


def _values(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for item in value.values():
            yield from _values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _values(item)
    elif value is not None:
        yield str(value)


def test_there_are_six_with_distinct_ids_and_dated_wording() -> None:
    questions = golden()
    assert [q["id"] for q in questions] == ["h1", "h2", "h3", "h4", "h5", "h6"]
    for q in questions:
        assert len(q["calls"]) >= 2 and q["answer"].strip() and q["entities"]
        assert "last night" not in q["question"] and "next week" not in q["question"]


@pytest.mark.parametrize("question", golden(), ids=lambda q: q["id"])
def test_the_calls_pass_the_guard_and_the_graph_gives_the_answer(
    box: Toolbox, question: dict[str, Any]
) -> None:
    results: list[list[dict[str, Any]]] = []
    for n, spec in enumerate(question["calls"]):
        rows = call(box, spec, results)
        problems = check(rows, spec["expect"])
        assert not problems, f"{question['id']} call {n} ({spec.get('query') or spec['tool']}): {problems}"
        results.append(rows)
    returned = {v for rows in results for row in rows for v in _values(row)}
    missing = [e for e in question["entities"] if e not in returned]
    assert not missing, f"{question['id']}: no call returned {missing}"


def test_a_wrong_expectation_is_caught() -> None:
    rows = [{"id": "HTL-L08", "alarmed": 12}, {"id": "HTL-L09", "alarmed": 11}]
    assert check(rows, {"rows": 2, "where": [{"match": {"id": "HTL-L08"}, "has": {"alarmed": 12}}]}) == []
    assert check(rows, {"rows": 3}) == ["2 rows, not 3"]
    assert check(rows, {"where": [{"match": {"id": "HTL-L09"}, "has": {"alarmed": 12}}]})
    assert check(rows, {"includes": {"id": ["HTL-L10"]}}) == ["no id 'HTL-L10'"]
