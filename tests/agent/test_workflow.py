"""The ambient workflow: an evidence pack per card, then one model call or the fallback card.

No test calls a model. The scripted stand-in the Ask tests use answers the card call; it needs
the session harness's hooks and in-process server, which a card call does not have, so
:func:`_scripted` lends it empty ones without touching the options the workflow builds.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
import relate
from claude_agent_sdk import HookMatcher, create_sdk_mcp_server

from barid.agent.inbox import InboxCard, read_cards
from barid.agent.mcp import Executor
from barid.agent.replay import replay
from barid.agent.runner import Backend
from barid.agent.settings import AgentSettings
from barid.agent.workflow import (
    CALL_BUDGET_USD,
    Budget,
    CardText,
    EvidencePack,
    card_options,
    evidence_pack,
    explain,
    fallback,
)
from barid.catalog import Catalog

TODAY = dt.date(2026, 12, 3)
SETTINGS = AgentSettings()
ACTION = "Put the zone on standby outside its timetable."


@pytest.fixture
def card(bundle_db: relate.Connection, catalog: Catalog) -> InboxCard:
    """A fault's card; the workflow words any card from its chips, whoever wrote its text before."""
    cards = [c for c in read_cards(bundle_db, catalog) if c["finding"]["kind"] == "fault"]
    return next((c for c in cards if c["text_source"] == "fallback"), cards[0])


def _pack(card: InboxCard, catalog: Catalog, direct: Executor) -> EvidencePack:
    return asyncio.run(evidence_pack(card, catalog=catalog, executor=direct))


def _answer(pack: EvidencePack, **finding: Any) -> dict[str, Any]:
    fact = pack.facts[0]
    return {
        "building": pack.card["where"]["site"],
        "summary": "One finding.",
        "findings": [
            {
                "claim": "The zone was cooled while its timetable kept it empty, as the fault detail shows.",
                "fault_ids": [pack.card["finding"]["id"]],
                "entity_ids": [],
                "evidence": [{"query_id": fact.query_id, "params": fact.params}],
                "recommended_action": ACTION,
                "estimate_id": None,
                "confidence": 0.7,
            }
            | finding
        ],
        "open_questions": [],
    }


async def _quiet(_data: Any, _tool_use_id: str | None, _context: Any) -> Any:
    return {}


def _scripted(model: Backend) -> Backend:
    """The scripted model, lent the session harness it drives; the workflow's options are kept."""

    async def backend(prompt: str, options: Any) -> AsyncIterator[Any]:
        harness = dataclasses.replace(
            options,
            mcp_servers={"barid": create_sdk_mcp_server("barid", "1.0.0", [])},
            hooks={
                **options.hooks,
                "PostToolUse": [HookMatcher(matcher=None, hooks=[_quiet])],
                "PostToolUseFailure": [HookMatcher(matcher=None, hooks=[_quiet])],
            },
        )
        async for message in model(prompt, harness):
            yield message

    return backend


def _explain(
    card: InboxCard,
    *,
    bundle: Path,
    db: relate.Connection,
    catalog: Catalog,
    direct: Executor,
    backend: Backend | None,
    budget: Budget | None = None,
) -> CardText:
    return asyncio.run(
        explain(
            card,
            store=bundle,
            db=db,
            catalog=catalog,
            executor=direct,
            settings=SETTINGS,
            backend=backend,
            budget=budget or Budget(TODAY),
            today=TODAY,
        )
    )


def test_the_evidence_pack_runs_the_card_chips_as_guarded_recorded_calls(
    card: InboxCard, catalog: Catalog, direct: Executor
) -> None:
    pack = _pack(card, catalog, direct)
    assert len(pack.calls) == len(card["evidence"]), "every chip is a recorded call"
    allowed = [c for c in pack.calls if c.decision == "allow"]
    assert [f.query_id for f in pack.facts] == [c.query_id for c in allowed]
    assert all(c.digest for c in allowed) and any(f.row_count for f in pack.facts)
    denied = [str(c.reason) for c in pack.calls if c.decision == "deny"]
    assert all("for Barid's own code" in reason for reason in denied), "the model sees what Ask could read"
    prompt = pack.prompt()
    assert card["id"] in prompt and all(f"query_id {f.query_id}" in prompt for f in pack.facts)
    assert _pack(card, catalog, direct).digest == pack.digest, "the same graph gives the same pack"


def test_a_grounded_answer_becomes_the_card_text_and_its_record_replays(
    *,
    card: InboxCard,
    bundle: Path,
    bundle_db: relate.Connection,
    catalog: Catalog,
    direct: Executor,
    scripted: Callable[..., Backend],
) -> None:
    pack = _pack(card, catalog, direct)
    budget = Budget(TODAY)
    text = _explain(
        card,
        bundle=bundle,
        db=bundle_db,
        catalog=catalog,
        direct=direct,
        backend=_scripted(scripted([], _answer(pack))),
        budget=budget,
    )
    assert (text.text_source, text.reason, text.recommended_action) == ("model", None, ACTION)
    assert text.cost_usd == 0.012 and budget.spent_usd == 0.012
    assert text.evidence == [c for c in card["evidence"] if c["query"] in {f.query_id for f in pack.facts}]
    record = text.record
    assert record is not None and record.question == pack.prompt() and record.diagnosis.findings[0].backed
    result = asyncio.run(replay(record, db=bundle_db, catalog=catalog, executor=direct))
    assert result.ok, [c.note for c in result.failures]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"evidence": [{"query_id": "agent_faults", "params": {}}]}, "cites no fact"),
        ({"claim": "The zone used 98765 kWh too much."}, "numbers the evidence does not hold: 98765"),
        ({"fault_ids": ["F-not-in-the-graph"]}, "ids the graph does not hold"),
        ({"fault_ids": []}, "does not name the card's finding"),
    ],
)
def test_an_answer_the_grader_refuses_leaves_the_fallback_card(
    *,
    card: InboxCard,
    bundle: Path,
    bundle_db: relate.Connection,
    catalog: Catalog,
    direct: Executor,
    scripted: Callable[..., Backend],
    change: dict[str, Any],
    reason: str,
) -> None:
    pack = _pack(card, catalog, direct)
    model = scripted([], _answer(pack, **change))
    text = _explain(
        card, bundle=bundle, db=bundle_db, catalog=catalog, direct=direct, backend=_scripted(model)
    )
    assert text.text_source == "fallback" and text.reason is not None and reason in text.reason
    assert (text.summary, text.recommended_action) == (card["summary"], card["recommended_action"])
    assert text.cost_usd == 0.012, "a refused answer still cost its call"


def test_the_fallback_card_is_complete_without_a_model(
    card: InboxCard, bundle: Path, bundle_db: relate.Connection, catalog: Catalog, direct: Executor
) -> None:
    text = _explain(card, bundle=bundle, db=bundle_db, catalog=catalog, direct=direct, backend=None)
    assert text == fallback(card, "no model is configured")
    assert (text.text_source, text.cost_usd, text.record) == ("fallback", None, None)
    assert text.summary == card["summary"] and text.recommended_action and text.evidence == card["evidence"]

    async def never(_prompt: str, _options: Any) -> AsyncIterator[Any]:
        raise AssertionError("over budget, the model must not be called")
        yield

    spent = Budget(TODAY, spent_usd=Budget(TODAY).cap_usd)
    text = _explain(
        card, bundle=bundle, db=bundle_db, catalog=catalog, direct=direct, backend=never, budget=spent
    )
    assert text.text_source == "fallback" and "budget" in str(text.reason)
    assert spent.allows(TODAY + dt.timedelta(days=1)) and spent.spent_usd == 0.0, "a new day, a new budget"

    async def broken(_prompt: str, _options: Any) -> AsyncIterator[Any]:
        raise RuntimeError("connection reset")
        yield

    text = _explain(card, bundle=bundle, db=bundle_db, catalog=catalog, direct=direct, backend=broken)
    assert text.text_source == "fallback" and text.reason == "the model call failed: connection reset"


def test_a_card_call_has_no_tools_and_may_only_answer() -> None:
    options = card_options(SETTINGS)
    assert (options.tools, options.allowed_tools, options.mcp_servers, options.setting_sources) == (
        [],
        [],
        {},
        [],
    )
    assert options.max_budget_usd == CALL_BUDGET_USD and options.output_format["type"] == "json_schema"
    gate = options.hooks["PreToolUse"][0].hooks[0]
    denied = asyncio.run(gate({"tool_name": "mcp__relate__read_cypher"}, "t", None))["hookSpecificOutput"]
    allowed = asyncio.run(gate({"tool_name": "StructuredOutput"}, "t", None))["hookSpecificOutput"]
    assert (denied["permissionDecision"], allowed["permissionDecision"]) == ("deny", "allow")
