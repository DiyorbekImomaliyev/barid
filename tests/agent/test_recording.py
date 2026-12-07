"""The recording plan, its estimate and its caps, without a model and (mostly) without a store."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from barid.agent.acceptance import _PROBLEMS, first_sentence  # pyright: ignore[reportPrivateUsage]
from barid.agent.cost import PRICES
from barid.agent.recording import (
    PLAN,
    REFERENCE,
    REFERENCE_LISTING_CHARS,
    Plan,
    PlanError,
    load_plan,
    one_turn_past_cap,
    question_of,
    reference_cost,
    usd_per_char,
)
from barid.agent.settings import SESSIONS
from barid.export import sessions as export_sessions


def _plan(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(PLAN.read_text(encoding="utf-8"))
    return data | changes


def test_the_committed_plan_loads_and_every_question_resolves() -> None:
    plan = load_plan()
    assert 12 <= len(plan.sessions) <= 18
    assert all(question_of(s) for s in plan.sessions)
    assert {s.site for s in plan.sessions} == {"QA-DOH", "QA-DOH-HOTEL"}
    assert plan.model in PRICES


def test_each_site_must_show_every_capability() -> None:
    data = _plan()
    data["sessions"] = [s for s in data["sessions"] if s["id"] != "hotel-days"]
    with pytest.raises(ValueError, match="QA-DOH-HOTEL shows similar_days"):
        Plan.model_validate(data)


def test_a_retract_must_follow_its_note() -> None:
    data = _plan()
    explore = next(s for s in data["sessions"] if s["id"] == "campus-explore")
    explore["after"][2]["at"] = "2026-09-01T08:00:00+03:00"
    with pytest.raises(ValueError, match="not an earlier note"):
        Plan.model_validate(data)


def test_a_step_is_held_to_the_command_contract() -> None:
    data = _plan()
    s5 = next(s for s in data["sessions"] if s["id"] == "s5")
    del s5["after"][0]["review_at"]
    with pytest.raises(ValueError, match="needs an end"):
        Plan.model_validate(data)


def test_load_plan_names_the_file_on_error(tmp_path: Path) -> None:
    bad = tmp_path / "plan.yaml"
    bad.write_text("model: m\n", encoding="utf-8")
    with pytest.raises(PlanError, match=r"plan\.yaml"):
        load_plan(bad)


def test_the_references_are_the_recorded_sessions_and_the_fit_is_close() -> None:
    from barid.agent.session import load_session  # noqa: PLC0415

    for ref in REFERENCE:
        path = SESSIONS / f"{ref.session}.json"
        if path.exists() and load_session(path).usage.output_tokens == ref.output_tokens:
            assert load_session(path).usage.cost_usd == pytest.approx(reference_cost(ref), abs=0.0005)
    rate = usd_per_char()
    for ref in REFERENCE:
        predicted = rate * (ref.tool_chars + REFERENCE_LISTING_CHARS)
        assert predicted == pytest.approx(reference_cost(ref), rel=0.12)


def test_the_hard_maximum_allows_one_full_turn_past_the_cap() -> None:
    past = one_turn_past_cap("claude-opus-5-5")
    assert 0.5 < past < 1.2
    assert one_turn_past_cap("claude-sonnet-5-5") == pytest.approx(past / 2)


def test_the_first_sentence_is_read_up_to_its_full_stop() -> None:
    assert first_sentence("Yes. The AHU ran on Saturdays.") == "Yes."
    assert first_sentence("No stop at all") == "No stop at all"


def test_acceptance_and_the_export_refuse_the_same_text() -> None:
    ours, theirs = _PROBLEMS, export_sessions._PROBLEMS  # pyright: ignore[reportPrivateUsage]
    assert [(w, p.pattern) for w, p in ours] == [(w, p.pattern) for w, p in theirs]


def test_the_listing_drops_the_cypher_text_and_keeps_every_query_a_session_must_show() -> None:
    import json  # noqa: PLC0415

    import relate  # noqa: PLC0415

    from barid.agent.guard import Guard  # noqa: PLC0415
    from barid.agent.recording import CAPABILITIES  # noqa: PLC0415
    from barid.agent.settings import CAMPUS_BUNDLE, QUERIES  # noqa: PLC0415
    from barid.agent.tools import LISTING, Toolbox  # noqa: PLC0415
    from barid.catalog import Catalog  # noqa: PLC0415

    if not CAMPUS_BUNDLE.exists():
        pytest.skip("the committed campus store is not present")
    db = relate.connect(str(CAMPUS_BUNDLE), read_only=True)
    try:
        guard = Guard(Catalog.load(QUERIES))
        now = Toolbox(db=db, guard=guard).list_queries()
        before = Toolbox(db=db, guard=guard, listing=2).list_queries()
    finally:
        db.close()
    assert LISTING == 3 and all("statement" not in e for e in now)
    assert [{k: v for k, v in e.items() if k != "statement"} for e in before] == now
    assert len(json.dumps(now, ensure_ascii=False)) < len(json.dumps(before, ensure_ascii=False)) / 2
    listed = {e["id"] for e in now}
    needed = {CAPABILITIES[c][0] for s in load_plan().sessions for c in s.shows} - {None}
    assert needed <= listed


def test_the_sign_in_line_names_the_method_and_never_a_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    from barid.agent import runner  # noqa: PLC0415

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-secret")
    assert runner.sign_in() == "an API key (ANTHROPIC_API_KEY)"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    status = {"loggedIn": True, "authMethod": "claude.ai", "email": "x"}
    monkeypatch.setattr(runner, "_auth_status", lambda: status)
    assert runner.sign_in() == "a Claude Code login (claude.ai)"
    monkeypatch.setattr(runner, "_auth_status", dict)
    assert runner.sign_in() is None


def test_acceptance_flags_a_cost_the_price_table_does_not_reproduce() -> None:
    from barid.agent import acceptance  # noqa: PLC0415
    from barid.agent.session import load_session  # noqa: PLC0415

    check = acceptance._check_cost  # pyright: ignore[reportPrivateUsage]
    record = load_session(SESSIONS / "s5.json")
    fine = acceptance.Verdict(record.id)
    check(record, fine)
    assert fine.ok and any("cache:" in n for n in fine.notes)
    usage = record.usage.model_copy(update={"cost_usd": (record.usage.cost_usd or 0) + 0.02})
    off = acceptance.Verdict(record.id)
    check(record.model_copy(update={"usage": usage}), off)
    assert off.problems and "check the claude-opus-5-5 prices" in off.problems[0]


def test_the_sessions_of_a_group_send_the_cli_the_same_prefix() -> None:
    """What reaches the CLI before the question is the same for every session of a group: the same
    command line (system prompt, tools, servers, model), and the question goes on standard input."""
    import dataclasses  # noqa: PLC0415

    import relate  # noqa: PLC0415
    from claude_agent_sdk._internal.transport.subprocess_cli import (  # noqa: PLC0415
        SubprocessCLITransport,  # pyright: ignore[reportPrivateImportUsage]
    )

    from barid.agent.guard import Guard  # noqa: PLC0415
    from barid.agent.horizon import store_horizon  # noqa: PLC0415
    from barid.agent.prompt import system_prompt  # noqa: PLC0415
    from barid.agent.runner import Recorder, build_options, store_site  # noqa: PLC0415
    from barid.agent.settings import CAMPUS_BUNDLE, QUERIES, AgentSettings  # noqa: PLC0415
    from barid.agent.tools import Toolbox  # noqa: PLC0415
    from barid.catalog import Catalog  # noqa: PLC0415

    if not CAMPUS_BUNDLE.exists():
        pytest.skip("the committed campus store is not present")
    catalog = Catalog.load(QUERIES)
    plan = load_plan()
    group = [s for s in plan.sessions if s.store == "stores/qa-doh-campus.rl" and not s.explore][:2]
    db = relate.connect(str(CAMPUS_BUNDLE), read_only=True)
    try:
        commands: list[list[str]] = []
        for session in group:
            guard = Guard(catalog)
            system = system_prompt(store_horizon(db, catalog), site=store_site(db) or session.site)
            question = question_of(session)
            assert question not in system and session.id not in system
            settings = AgentSettings(model=plan.model, max_budget_usd=plan.session_cap_usd)
            options = build_options(
                CAMPUS_BUNDLE, settings, Recorder(guard), Toolbox(db=db, guard=guard), system=system
            )
            options = dataclasses.replace(options, cli_path="claude")
            command = SubprocessCLITransport(prompt=question, options=options)._build_command()  # pyright: ignore[reportPrivateUsage]
            assert not any(question in part for part in command)
            commands.append(command)
    finally:
        db.close()
    assert len(commands) == 2 and commands[0] == commands[1]


def test_the_cache_measurement_gives_each_session_and_the_total_as_the_api_returned_them() -> None:
    from barid.agent.recording import cache_measurement  # noqa: PLC0415
    from barid.agent.session import Usage, load_session  # noqa: PLC0415

    s1, s2 = load_session(SESSIONS / "s1.json"), load_session(SESSIONS / "s2.json")
    first = s1.model_copy(
        update={"usage": Usage(input_tokens=16, cache_creation_tokens=40_000, cache_read_tokens=0)}
    )
    second = s2.model_copy(
        update={
            "usage": Usage(
                input_tokens=14,
                cache_creation_tokens=10_000,
                cache_read_tokens=30_000,
                first_turn_cache_read=5_800,
            )
        }
    )
    head, one, two, total = cache_measurement([first, second])
    assert head.split()[:5] == ["session", "uncached", "written", "read", "read"]
    assert one.split() == ["s1", "16", "40,000", "0", "0.0", "%", "-"]
    assert two.split() == ["s2", "14", "10,000", "30,000", "75.0", "%", "5,800"]
    assert total.split() == ["total", "30", "50,000", "30,000", "37.5", "%", "over", "2", "sessions"]
