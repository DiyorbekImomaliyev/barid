"""Evaluation metrics against the scenario file, and the report they produce."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.agent.diagnosis import Diagnosis, Evidence, Finding
from barid.agent.eval import (
    Question,
    evaluate,
    load_questions,
    markdown,
    score,
    summarise,
    truth,
    write_report,
)
from barid.agent.guard import READ_CYPHER
from barid.agent.savings import SavingEstimate, estimate
from barid.agent.scope import saving_views
from barid.agent.session import SessionRecord, ToolCall, Usage, load_session, save_session
from barid.agent.settings import SESSIONS
from barid.catalog import Catalog
from barid.twin.scenario import CampusScenario, load_scenario


@pytest.fixture(scope="module")
def campus() -> CampusScenario:
    return load_scenario()


def test_the_question_set_covers_every_scenario(campus: CampusScenario) -> None:
    questions = load_questions()
    assert [q.id for q in questions] == ["s1", "s2", "s3", "s4", "s5", "flagship"]
    # the set was recorded on the faults of 2024-2025; those still running when the data ends have
    # no question yet, and the set must say so here rather than miss them quietly
    asked = {s for q in questions for s in q.scenarios}
    assert asked <= {s.id for s in campus.scenarios}
    assert {s.id for s in campus.scenarios} - asked == {"S6", "S7", "S8", "S9"}
    for question in questions:
        for scenario_id in (*question.scenarios, *question.core):
            campus.scenario(scenario_id)
        assert "AHU" not in question.question and "ETS-" not in question.question  # asked, not answered


def test_truth_comes_from_the_scenario_file(campus: CampusScenario) -> None:
    s1 = truth(Question(id="s1", question="q", scenarios=["S1"], core=["S1"]), campus)
    assert {"LH-L1-Z3", "LH-R107", "LH-AHU-2", "QA-DOH-LH", "QA-DOH", "QA-DOH-ENG"} <= s1.correct
    assert s1.core == {"LH-L1-Z3", "LH-L1-Z4", "LH-AHU-2", "LH-L1-Z3-VAV", "LH-L1-Z4-VAV"}
    flagship = truth(
        Question(id="f", question="q", scenarios=["S1"], core=["S1"], interventions=["I1"]), campus
    )
    assert "I1" in flagship.core and "I1" in flagship.correct


def _finding(
    entity_ids: list[str],
    fault_ids: list[str],
    *,
    backed: bool,
    unknown: list[str],
    saving: SavingEstimate | None = None,
) -> Finding:
    return Finding(
        claim="c",
        fault_ids=fault_ids,
        entity_ids=entity_ids,
        evidence=[Evidence(query_id="q", params={}, call=1 if backed else None, row_count=1, digest="d")],
        recommended_action="a",
        confidence=0.5,
        severity=None,
        severity_level=None,
        saving=saving,
        outcomes=[],
        path=[],
        unknown_ids=unknown,
        issues=[],
    )


def _record(diagnosis: Diagnosis, calls: list[ToolCall]) -> SessionRecord:
    return SessionRecord(
        id="s3",
        question_id="s3",
        question="q",
        model="m",
        prompt_hash="h",
        store="stores/qa-doh-campus.rl",
        explore=False,
        created_at="t",
        sdk_version="0",
        tool_calls=calls,
        estimates=[],
        report=None,
        diagnosis=diagnosis,
        usage=Usage(input_tokens=10, output_tokens=5, cache_read_tokens=85, duration_ms=12_300, cost_usd=0.5),
    )


def _call(n: int, decision: str, *, explore: bool = False) -> ToolCall:
    return ToolCall(
        n=n,
        tool=READ_CYPHER,
        input={},
        decision=decision,
        reason="",  # type: ignore[arg-type]
        query_id=None if explore else "agent_faults",
        explore=explore,
    )


def test_scores(
    bundle_db: relate.Connection, catalog: Catalog, campus: CampusScenario, fault_of: Any
) -> None:
    fault = fault_of("ahu_cooling_on_weekend", "ENG-AHU-1")
    saving = estimate(bundle_db, catalog, [fault])
    diagnosis = Diagnosis(
        question="q",
        model="m",
        building="QA-DOH-ENG",
        summary="s",
        open_questions=[],
        issues=[],
        findings=[
            _finding(["ENG-L0-Z1", "LIB-AHU-2"], [fault], backed=True, unknown=[], saving=saving),
            _finding(["GHOST-1"], [], backed=False, unknown=["GHOST-1"], saving=saving),
        ],
    )
    calls = [_call(1, "allow"), _call(2, "deny"), _call(3, "allow", explore=True), _call(4, "allow")]
    question = Question(id="s3", question="q", scenarios=["S3"], core=["S3"])
    result = score(
        question,
        _record(diagnosis, calls),
        diagnosis=diagnosis,
        expected=truth(question, campus),
        db=bundle_db,
        catalog=catalog,
        replay_ok=True,
    )
    assert result.named == ["ENG-AHU-1", "ENG-L0-Z1", "GHOST-1", "LIB-AHU-2"]  # the fault adds its equipment
    assert result.precision == 0.5 and result.false_positives == ["GHOST-1", "LIB-AHU-2"]
    assert result.recall == 0.4 and result.missed == ["ENG-L0-Z2", "ENG-L0-Z3", "ENG-L1-Z1"]
    assert result.compliance == round(2 / 3, 3) and result.first_try_compliance == 0.75
    assert result.evidence_completeness == 0.5
    assert result.hallucination_rate == round(1 / 6, 3) and result.unknown == ["GHOST-1"]
    assert (result.tool_calls, result.denied, result.latency_s, result.input_tokens) == (4, 1, 12.3, 95)
    [line] = result.estimates  # two findings cite one estimate
    assert line.startswith(f"{saving.estimate_id} weekend_schedule") and "kWh_th" in line
    assert result.recall_observable == 0.4 and result.unobservable == []

    summary = summarise([result], model="m", store="stores/qa-doh-campus.rl")
    assert summary["headline"]["evidence_completeness"] == 0.5 and summary["replayed_ok"] == 1
    text = markdown(summary)
    assert (
        "| s3 | 2 | 50 % | 40 % | 40 % | 67 %" in text
        and "Not in the graph: GHOST-1." in text
        and "simulated" in text
    )


def test_observable_recall_sets_aside_what_the_store_cannot_measure(
    bundle_db: relate.Connection, catalog: Catalog, campus: CampusScenario
) -> None:
    question = next(q for q in load_questions() if q.id == "s5")
    expected = truth(question, campus)
    measured = bundle_db.execute(
        "UNWIND $ids AS id MATCH (n {id: id}) WHERE EXISTS { MATCH (:Point)-[:POINT_OF]->(n) } "
        "RETURN n.id AS id ORDER BY id",
        {"ids": sorted(expected.core)},
    ).fetchall()
    named = [str(r["id"]) for r in measured]
    unmeasured = sorted(expected.core - set(named))
    assert named and unmeasured  # S5 plants fan-coil units that have no points
    diagnosis = Diagnosis(
        question="q",
        model="m",
        building="QA-DOH-ADM",
        summary="s",
        open_questions=[],
        issues=[],
        findings=[_finding(named, [], backed=True, unknown=[])],
    )
    result = score(
        question,
        _record(diagnosis, []),
        diagnosis=diagnosis,
        expected=expected,
        db=bundle_db,
        catalog=catalog,
        replay_ok=True,
    )
    assert result.recall == round(len(named) / len(expected.core), 3) and result.recall_observable == 1.0
    assert [u.split(" ")[0] for u in result.unobservable] == unmeasured
    assert all("no point measures it and no meter meters it" in u for u in result.unobservable)
    text = markdown(summarise([result], model="m", store="x", as_of="2025-12-31"))
    assert "Recall of observable core entities: 100 %" in text and "Planted but unobservable: " in text
    assert "against `x`, the campus as of 2025-12-31 (model `m`)" in text


def test_empty_answers_have_no_ratios(
    bundle_db: relate.Connection, catalog: Catalog, campus: CampusScenario
) -> None:
    diagnosis = Diagnosis(
        question="q", model="m", building=None, summary="", findings=[], open_questions=[], issues=["stopped"]
    )
    question = Question(id="s4", question="q", scenarios=["S4"], core=["S4"])
    result = score(
        question,
        _record(diagnosis, []),
        diagnosis=diagnosis,
        expected=truth(question, campus),
        db=bundle_db,
        catalog=catalog,
        replay_ok=False,
    )
    assert (result.precision, result.recall, result.compliance, result.evidence_completeness) == (
        None,
        0.0,
        None,
        None,
    )
    assert "n/a" in markdown(summarise([result], model=None, store="x"))


def test_evaluate_replays_each_recorded_question(
    tmp_path: Path, bundle_db: relate.Connection, catalog: Catalog, campus: CampusScenario
) -> None:
    diagnosis = Diagnosis(
        question="q", model="m", building="QA-DOH-ENG", summary="s", findings=[], open_questions=[], issues=[]
    )
    save_session(_record(diagnosis, []), tmp_path)
    seen: list[str] = []

    async def replayer(record: SessionRecord) -> tuple[Diagnosis, bool]:
        seen.append(record.id)
        return record.diagnosis, True

    questions = load_questions()
    scores = asyncio.run(
        evaluate(questions, tmp_path, campus=campus, db=bundle_db, catalog=catalog, replayer=replayer)
    )
    assert seen == ["s3"] and [s.id for s in scores] == ["s3"]
    paths = write_report(summarise(scores, model="m", store="x"), tmp_path / "report")
    assert json.loads(paths[0].read_text())["questions"] == 1 and paths[1].read_text().startswith(
        "# Agent evaluation"
    )


@pytest.mark.parametrize(
    "session",
    # The evaluation scores the campus questions (questions.yaml); the other sessions have no truth.
    [p for p in sorted(SESSIONS.glob("*.json")) if p.stem in {q.id for q in load_questions()}],
    ids=lambda p: p.stem,
)
def test_the_report_lists_each_recorded_estimate_once_with_its_number_where_quantified(
    session: Path, bundle_db: relate.Connection, catalog: Catalog, campus: CampusScenario
) -> None:
    record = load_session(session)
    question = next(q for q in load_questions() if q.id == record.question_id)
    result = score(
        question,
        record,
        diagnosis=record.diagnosis,
        expected=truth(question, campus),
        db=bundle_db,
        catalog=catalog,
        replay_ok=True,
    )
    views = [v for v in saving_views(record.diagnosis.findings) if v is not None]
    assert len(result.estimates) == len({v.estimate.estimate_id for v in views})
    for view in views:
        if view.status == "quantified":
            assert f"{view.estimate.kwh:,.0f} kWh_th" in " ".join(result.estimates)
    assert not any(" 0 kWh_th" in line for line in result.estimates)
