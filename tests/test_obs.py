"""Observability (ADR 0023): JSON logs, one QueryTrace per catalogue query, outside replay digests."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
import relate

from barid import obs
from barid.agent.guard import READ_CYPHER, Guard
from barid.agent.runner import Recorder
from barid.agent.session import result_facts
from barid.catalog import Catalog, Query
from barid.store import run

QUERIES = Path(__file__).resolve().parents[1] / "queries"
STATEMENT = "UNWIND range(1, $n) AS x RETURN x"


def _query(statement: str = STATEMENT) -> Query:
    return Query(
        id="t_range",
        title="t",
        description="d",
        statement=statement,
        path=Path("t_range.cypher"),
        kind="catalog",
        params={"n": "how many"},
    )


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(QUERIES)


@pytest.fixture
def db() -> relate.Connection:
    return relate.connect(":memory:")


def test_a_catalogue_run_emits_one_trace_with_id_rows_and_a_positive_time(db: relate.Connection) -> None:
    with obs.capture() as seen:
        rows = run(db, _query(), {"n": 7})
    assert len(rows) == 7
    (trace,) = seen.traces
    assert (trace.query_id, trace.rows, trace.surface, trace.timed_out) == ("t_range", 7, "python", False)
    assert trace.ms > 0
    assert trace.params_digest == obs.params_digest({"n": 7}) != obs.params_digest({"n": 8})
    assert seen.named("query.trace")[0]["query_id"] == "t_range"


def test_a_slow_query_on_a_timeout_logs_query_timeout_and_still_raises(db: relate.Connection) -> None:
    slow = _query("UNWIND range(1, 100000000) AS x RETURN sum(x * x) AS s")
    with obs.capture() as seen, pytest.raises(relate.OperationalError):
        run(db, slow, timeout_s=0.1)
    (trace,) = seen.traces
    assert trace.timed_out and trace.rows == 0 and trace.ms >= 100
    (event,) = seen.named("query.timeout")
    assert event["query_id"] == "t_range" and event["level"] == "warning"
    assert db.statement_timeout is None, "the timeout is set for this call only"


def test_a_failing_query_that_is_not_a_timeout_is_traced_as_such(db: relate.Connection) -> None:
    with obs.capture() as seen, pytest.raises(relate.Error):
        run(db, _query("RETURN nonsense("))
    assert [t.timed_out for t in seen.traces] == [False] and not seen.named("query.timeout")


def test_logs_are_one_json_object_per_line_on_stderr(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BARID_LOG_LEVEL", raising=False)
    obs.log("ingest.rejected", reason="late", points=3)
    obs.log("query.trace", level="debug", query_id="hidden")
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert (record["event"], record["level"], record["reason"], record["points"]) == (
        "ingest.rejected",
        "info",
        "late",
        3,
    )
    monkeypatch.setenv("BARID_LOG_LEVEL", "debug")
    obs.log("query.trace", level="debug", query_id="shown")
    assert "shown" in capsys.readouterr().err


def test_an_unknown_level_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown log level"):
        obs.log("x", level="loud")


def _rows_response(rows: list[list[Any]]) -> dict[str, Any]:
    return {"columns": ["x"], "rows": rows}


def test_traces_never_enter_a_digest_so_a_recording_is_unchanged(catalog: Catalog) -> None:
    """Two runs with different timings give the same digest and the same call apart from its time."""
    guard = Guard(catalog)
    statement = "agent_campus_overview"
    recorded: list[tuple[Any, ...]] = []
    for delay in (0.0, 0.05):
        recorder = Recorder(guard)
        recorder.before("u1", READ_CYPHER, {"statement": statement, "parameters": {"limit": 5}})
        time.sleep(delay)
        text = json.dumps(_rows_response([[1]]))
        recorder.after("u1", READ_CYPHER, [{"type": "text", "text": text}])
        (call,) = recorder.calls
        # A call records its time and cost for the screen to show; they enter no digest.
        untimed = call.model_dump_json(exclude={"ms", "cost_usd"})
        recorded.append((untimed, result_facts(READ_CYPHER, text).digest))
        (trace,) = recorder.traces
        assert trace.surface == "mcp" and trace.query_id == statement and trace.rows == 1
        recorded[-1] += (trace.ms,)
    assert recorded[0][:2] == recorded[1][:2]
    assert recorded[0][2] != recorded[1][2], "the timings differ; the recordings do not"


def test_the_agent_hook_traces_only_allowed_catalogue_calls(catalog: Catalog) -> None:
    recorder = Recorder(Guard(catalog))
    recorder.before("a", READ_CYPHER, {"statement": "MATCH (n) RETURN n", "parameters": {"limit": 5}})
    recorder.after("a", READ_CYPHER, [{"type": "text", "text": json.dumps(_rows_response([]))}])
    recorder.before("b", READ_CYPHER, {"statement": "agent_campus_overview", "parameters": {"limit": 5}})
    recorder.failed("b", "query timed out after 10000ms")
    (trace,) = recorder.traces
    assert trace.query_id == "agent_campus_overview" and trace.timed_out
