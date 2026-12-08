"""A rehearsal of the recording plan, driven by the stub model: no network, no API key, no cost.

The stub of ``test_recording_chain`` stands in for the model only. Each session runs through the
real runner into a scratch folder, then the chain runs on copies: the approvals file, the store
builds, the web export and the acceptance checks. The committed sessions and approvals must come
out byte for byte as they went in. Promotion copies a rehearsal session as recorded, and a normal
run on the plan's model then counts it as done.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest
import relate
from test_recording_chain import Stub, _stub

from barid.agent import runner
from barid.agent.cost import price_of
from barid.agent.guard import SEARCH
from barid.agent.recording import PlanError, PlannedSession, Run, load_plan, record_plan
from barid.agent.rehearsal import KNOWN_SEARCH, Rehearsal, promote, rehearse, render
from barid.agent.session import load_session, save_session
from barid.agent.settings import APPROVALS, QUERIES, SESSIONS, AgentSettings
from barid.catalog import Catalog
from barid.export.sessions import sessions_json
from barid.twin.scenario import load_scenario

REPO = Path(__file__).resolve().parents[2]
CAMPUS, SNAPSHOT, HOTEL = "stores/qa-doh-campus.rl", "stores/qa-doh-campus-2025.rl", "stores/qa-doh-hotel.rl"
SUBSET = ("flagship", "s5", "campus-explore", "h2", "hotel-days")
"""Both sites, the snapshot, Explore, and every kind of follow-up (as test_recording_chain)."""
MODEL = "claude-haiku-5-5"
Rehearsed = tuple[Rehearsal, list[Run], dict[str, str]]
"""The rehearsal, the runs consent was asked for, and the committed files' digests before it."""

pytestmark = [
    pytest.mark.cli,
    pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not on PATH"),
    pytest.mark.skipif(not (REPO / HOTEL).exists(), reason="the committed stores are not present"),
]


def _digests() -> dict[str, str]:
    """Every committed session file and the committed approvals, by content."""
    files = [*sorted(p for p in SESSIONS.rglob("*") if p.is_file()), APPROVALS]
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def _stub_for(planned: PlannedSession, store: Path, db: relate.Connection) -> Stub:
    stub = _stub(planned, store, db)
    if planned.id == "hotel-days":
        # A search with no kinds also finds inbox cards, which a fresh build writes after the
        # ledger: the known issue the rehearsal labels rather than hides.
        stub.steps.insert(1, (SEARCH, {"text": "restaurant air handler", "limit": 5}))
    return stub


async def _stub_runner(
    question: str, *, store: Path, db: relate.Connection, settings: AgentSettings, **kw: Any
) -> Any:
    planned = {s.id: s for s in load_plan().sessions}
    stub = _stub_for(planned[str(kw["question_id"])], store, db)
    return await runner.run_session(question, store=store, db=db, settings=settings, backend=stub, **kw)


def _no_model(*_a: Any, **_k: Any) -> Any:
    pytest.fail("this must not reach a model")


def _promote(source: Path, sessions: Path, session: str, *, force: bool = False) -> list[str]:
    catalog = Catalog.load(QUERIES)
    return promote(
        load_plan(), source=source, sessions=sessions, only=[session], force=force, root=REPO, catalog=catalog
    )


@pytest.fixture(scope="module")
def rehearsed(tmp_path_factory: pytest.TempPathFactory) -> Rehearsed:
    """One rehearsal of the subset for the module: it records five sessions and builds three stores."""
    before = _digests()
    asked: list[Run] = []
    rehearsal = rehearse(
        load_plan(),
        out=tmp_path_factory.mktemp("rehearsal"),
        model=MODEL,
        root=REPO,
        catalog=Catalog.load(QUERIES),
        say=lambda _line: None,
        runner=_stub_runner,
        consent=lambda r: asked.append(r) is None,
        only=SUBSET,
        campus=load_scenario(),
        export=sessions_json,
    )
    return rehearsal, asked, before


def test_the_rehearsal_runs_the_chain_on_copies(rehearsed: Rehearsed) -> None:
    rehearsal, asked, before = rehearsed
    plan = load_plan()
    assert _digests() == before, "the committed sessions and approvals are untouched"
    assert len(asked) == 1 and set(rehearsal.run.recorded) == set(SUBSET)
    scale = price_of(MODEL).cache_write / price_of(plan.model).cache_write
    assert rehearsal.session_cap == pytest.approx(plan.session_cap_usd * scale)
    assert rehearsal.total_cap == pytest.approx(plan.total_cap_usd * scale)
    for session in SUBSET:
        assert load_session(rehearsal.out / "sessions" / f"{session}.json").model == MODEL
    assert set(rehearsal.built) == {SNAPSHOT, CAMPUS, HOTEL}
    assert all(path.is_relative_to(rehearsal.out) for path in rehearsal.built.values())

    # The pipeline is green; a known issue is labelled, never a silent pass.
    results = {r.id: r for r in rehearsal.results}
    assert set(results) == set(SUBSET) and rehearsal.problems == []
    for result in results.values():
        for check in result.pipeline:
            assert check.status in {"ok", "known", "n/a"}, (result.id, check)
            if check.status == "known":
                assert KNOWN_SEARCH in check.detail, (result.id, check)
    checks = {(r.id, c.name): c for r in results.values() for c in r.pipeline}
    assert checks["flagship", "verified"].detail == "qa-doh-campus-2025: verified, qa-doh-campus: verified"
    for session in ("flagship", "s5", "campus-explore", "h2"):
        assert checks[session, "follow-ups"].status == "ok", checks[session, "follow-ups"]
        assert checks[session, "exported"].status == "ok", checks[session, "exported"]
    assert checks["hotel-days", "follow-ups"].status == "n/a"
    assert rehearsal.pipeline_ok

    # Quality: every acceptance check reported, and the signals beside the committed recording's.
    for result in results.values():
        assert [c.name for c in result.quality][:3] == ["answer", "capability", "card"]
        assert result.signals is not None and result.signals.model == MODEL and result.signals.calls > 0
    for session in ("flagship", "h2"):
        signals = results[session].signals
        assert signals is not None and signals.precision is not None and signals.recall is not None
    for session in SUBSET:  # every planned session is recorded now, on the plan's model
        committed = results[session].committed
        assert committed is not None and committed.model == load_plan().model

    lines = render(rehearsal)
    text = "\n".join(lines)
    assert "PIPELINE: a failure here is a defect of the tool." in text
    assert "QUALITY: a weaker model may fail these" in text and "Pipeline: green" in text
    assert all(any(line.startswith(session) for line in lines) for session in SUBSET)


def test_promote_keeps_the_model_and_a_normal_run_counts_it(rehearsed: Rehearsed, tmp_path: Path) -> None:
    rehearsal, _, _ = rehearsed
    plan = load_plan()
    sessions = tmp_path / "sessions"
    assert _promote(rehearsal.out, sessions, "flagship") == [f"promoted flagship ({MODEL})"]
    source = rehearsal.out / "sessions" / "flagship.json"
    assert (sessions / "flagship.json").read_bytes() == source.read_bytes(), "copied exactly as recorded"

    run = record_plan(
        plan,
        root=REPO,
        sessions=sessions,
        session_cap=plan.session_cap_usd,
        total_cap=plan.total_cap_usd,
        only=["flagship"],
        dry_run=False,
        consent=_no_model,
        say=lambda _line: None,
        runner=_no_model,
        catalog=Catalog.load(QUERIES),
    )
    assert run.recorded == [] and [(r.done, r.model) for r in run.rows] == [(True, MODEL)]
    assert _promote(rehearsal.out, sessions, "flagship") == [f"flagship: already promoted ({MODEL})"]


def test_promote_refuses_a_session_that_fails_acceptance_unless_forced(
    rehearsed: Rehearsed, tmp_path: Path
) -> None:
    rehearsal, _, _ = rehearsed
    record = load_session(rehearsal.out / "sessions" / "s5.json")
    diagnosis = record.diagnosis.model_copy(update={"summary": "I looked at the data and found one fault."})
    source = tmp_path / "rehearsal"
    save_session(record.model_copy(update={"diagnosis": diagnosis}), source / "sessions")
    sessions = tmp_path / "sessions"

    refused = _promote(source, sessions, "s5")
    assert len(refused) == 1 and refused[0].startswith(f"refused s5 ({MODEL}): ")
    assert "the first sentence does not answer" in refused[0]
    assert not (sessions / "s5.json").exists()

    forced = _promote(source, sessions, "s5", force=True)
    assert len(forced) == 1 and forced[0].startswith(f"promoted s5 ({MODEL}), forced past: ")
    assert (sessions / "s5.json").read_bytes() == (source / "sessions" / "s5.json").read_bytes()


def test_a_rehearsal_never_writes_into_the_committed_sessions(tmp_path: Path) -> None:
    plan, catalog = load_plan(), Catalog.load(QUERIES)
    for out in (SESSIONS / "rehearsal", SESSIONS.parent):
        with pytest.raises(PlanError, match="committed"):
            rehearse(
                plan, out=out, root=REPO, catalog=catalog, say=_no_model, runner=_no_model, consent=_no_model
            )
    assert not (SESSIONS / "rehearsal").exists()

    lines: list[str] = []
    dry = rehearse(
        plan,
        out=tmp_path,
        root=REPO,
        catalog=catalog,
        say=lines.append,
        runner=_no_model,
        consent=_no_model,
        only=SUBSET,
        dry_run=True,
    )
    assert not dry.chained and dry.run.recorded == [] and not list(tmp_path.rglob("*.json"))
    assert "Dry run: nothing was recorded." in lines
    assert render(dry)[-1] == "The chain did not run: a dry run, or no consent."
