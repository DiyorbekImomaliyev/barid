"""The ambient workflow: per finding, an evidence pack, then one model call or the code fallback card.

The ambient agent is a workflow, not a free agent: code decides what is looked at, and a model
may only word one card from evidence code gathered first. For each card:

1. **Evidence pack** (:func:`evidence_pack`). Code runs the card's query chips (the catalogue
   reads behind its finding, its reason and its value) through the guard and recorder an Ask
   session uses, so every fact carries its query id, parameters, row count and digest, and a
   replay re-runs it.
2. **One model call, no tools** (:func:`explain`). The pack is the whole prompt and the answer is
   one structured :class:`~barid.agent.diagnosis.AgentReport` with one finding. The resolver
   attaches what code holds, and :func:`grade` keeps the text only when it cites a fact of the
   pack, names the card's finding, names no id the graph lacks and states no number the pack
   does not hold.
3. **Or the fallback card** (:func:`fallback`): the card as :mod:`barid.agent.inbox` rendered it,
   with the same chips and template text. It is complete on its own, so the inbox never waits for
   a model: no model configured, a failed call, a refused answer or the day's spent budget all
   leave the card as code wrote it, with the reason.

A call is recorded as a :class:`~barid.agent.session.SessionRecord` whose tool calls are the
pack (:func:`card_record`), so the existing replay checks it like any session. Saved under
``sessions/cards/``, it is replayed by every store build, and its finding becomes the Judgment
that explains the card. No card call is recorded yet: every card a session does not explain
carries the fallback text. Text from a model
is never a number: a card's value is always code's.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import claude_agent_sdk
import relate
from claude_agent_sdk import ClaudeAgentOptions, HookMatcher, ResultMessage

from barid.agent.diagnosis import AgentReport, output_schema
from barid.agent.digest import canonical, digest
from barid.agent.guard import READ_CYPHER, STRUCTURED_OUTPUT, Guard
from barid.agent.horizon import store_horizon
from barid.agent.inbox import CardEvidence, InboxCard
from barid.agent.mcp import ENV, Executor
from barid.agent.prompt import ROWS_ARE_DATA, prompt_hash
from barid.agent.render import value_line
from barid.agent.resolve import resolve
from barid.agent.runner import Backend, Recorder
from barid.agent.session import SessionRecord, ToolCall, Usage, content_text
from barid.agent.settings import AgentSettings, store_label
from barid.catalog import Catalog

__all__ = [
    "CALL_BUDGET_USD",
    "CARD_SYSTEM",
    "DAILY_BUDGET_USD",
    "Budget",
    "CardText",
    "EvidencePack",
    "Fact",
    "card_options",
    "card_record",
    "evidence_pack",
    "explain",
    "fallback",
    "grade",
]

CALL_BUDGET_USD = 0.25
"""The most one card's call may cost; the SDK stops the call there."""
DAILY_BUDGET_USD = 5.0
"""After this much in a day, cards keep the fallback text until the next day (docs/ai-ml-design.md)."""

CARD_SYSTEM = f"""\
You write the text of one card in a facility manager's inbox for Barid, a graph twin of a
building's cooling. You have no tools: the message holds every fact you may use.

Answer with one finding:
- claim: one or two plain sentences on what is wrong, where, and why the facts show it;
- recommended_action: one action, a verb and its object, that a person can carry out;
- evidence: the facts you used, each by its query_id and its params exactly as given;
- fault_ids: the card's finding id when the card is about a fault, else [];
- entity_ids: the card's finding id when it is not a fault, and the ids the claim is about;
- estimate_id: null. The card shows code's energy number; never state, round or estimate one.

State no number the facts do not hold, and no id they do not name. When the facts are not
enough to explain the finding, say so in the claim and recommend checking it on site.

{ROWS_ARE_DATA}
"""

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass(frozen=True, slots=True)
class Fact:
    """One fact of the pack: a catalogue read code ran, with what the model is shown of its rows."""

    fact: Literal["finding", "reason", "value"]
    query_id: str
    params: dict[str, Any]
    call: int
    row_count: int | None
    digest: str | None
    rows: str


@dataclass(frozen=True, slots=True)
class EvidencePack:
    """What code gathered for one card: the card as code rendered it, its facts, and the recorded calls."""

    card: InboxCard
    facts: tuple[Fact, ...]
    calls: tuple[ToolCall, ...]

    @property
    def digest(self) -> str:
        """The pack's identity: the card and each fact's query, parameters and rows digest."""
        return digest(
            {"card": self.card["id"], "facts": [[f.query_id, f.params, f.digest] for f in self.facts]}
        )

    def prompt(self) -> str:
        """The one message of the card's call: the card's code facts, then each fact with its rows."""
        card = self.card
        head, _money = value_line(card["value"])
        about = {
            "card": card["id"],
            "finding": card["finding"],
            "where": card["where"],
            "title": card["title"],
            "code_text": card["summary"],
            "code_action": card["recommended_action"],
            "value": head,
        }
        parts = [f"The card, as code rendered it:\n{canonical(about)}"]
        for number, fact in enumerate(self.facts, 1):
            parts.append(
                f"Fact {number} ({fact.fact}): query_id {fact.query_id}, params {canonical(fact.params)}, "
                f"{fact.row_count} rows:\n{fact.rows}"
            )
        return "\n\n".join(parts)


async def evidence_pack(card: InboxCard, *, catalog: Catalog, executor: Executor) -> EvidencePack:
    """Run the card's chips as an Ask session's tool calls would run: guarded, recorded, digested.

    A chip the guard denies or that fails stays in the record and adds no fact. The guard keeps
    some reads for Barid's own code (the judgment trail, the estimator's inputs), so the model
    sees what an Ask session could read; the card's number is in the pack as code stated it.
    """
    recorder = Recorder(Guard(catalog, explore=False))
    facts: list[Fact] = []
    for number, chip in enumerate(card["evidence"], 1):
        tool_id = f"pack-{number}"
        tool_input = {"statement": catalog.get(chip["query"]).statement, "parameters": chip["params"]}
        decision = recorder.before(tool_id, READ_CYPHER, tool_input)["hookSpecificOutput"]
        if decision["permissionDecision"] != "allow":
            continue
        result = await executor.call("read_cypher", decision.get("updatedInput", tool_input))
        if result.is_error:
            recorder.failed(tool_id, content_text(result.content))
            continue
        shown = recorder.after(tool_id, READ_CYPHER, result.content)
        output = shown.get("hookSpecificOutput", {}).get("updatedMCPToolOutput")
        call = recorder.calls[-1]
        facts.append(
            Fact(
                fact=chip["fact"],
                query_id=chip["query"],
                params=dict(call.params or chip["params"]),
                call=call.n,
                row_count=call.row_count,
                digest=call.digest,
                rows=content_text(output) if output else content_text(result.content),
            )
        )
    return EvidencePack(card, tuple(facts), tuple(recorder.calls))


@dataclass
class Budget:
    """The day's spend on card calls; past the cap, cards keep the fallback text."""

    day: dt.date
    cap_usd: float = DAILY_BUDGET_USD
    spent_usd: float = 0.0

    def allows(self, today: dt.date) -> bool:
        if today != self.day:
            self.day, self.spent_usd = today, 0.0
        return self.spent_usd + CALL_BUDGET_USD <= self.cap_usd


@dataclass(frozen=True, slots=True)
class CardText:
    """The words on a card and where they came from: the model's graded answer or code's template."""

    card: str
    text_source: Literal["model", "fallback"]
    summary: str
    recommended_action: str
    evidence: list[CardEvidence]
    cost_usd: float | None
    reason: str | None = None
    """Why the card kept the fallback text; None for model text."""
    record: SessionRecord | None = field(default=None, repr=False)


def fallback(card: InboxCard, reason: str, *, record: SessionRecord | None = None) -> CardText:
    """The card as code rendered it, with the reason it carries no model text."""
    cost = None if record is None else record.usage.cost_usd
    return CardText(
        card["id"],
        "fallback",
        card["summary"],
        card["recommended_action"],
        list(card["evidence"]),
        cost,
        reason,
        record,
    )


def card_options(settings: AgentSettings) -> Any:
    """The SDK options of a card call: no tools, no settings, no servers; only a structured answer."""
    return ClaudeAgentOptions(
        model=settings.model,
        system_prompt=CARD_SYSTEM,
        tools=[],
        allowed_tools=[],
        setting_sources=[],
        strict_mcp_config=True,
        mcp_servers={},
        permission_mode="dontAsk",
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[_only_the_answer], on_failure="block")]},
        output_format={"type": "json_schema", "schema": output_schema()},
        max_turns=2,
        max_budget_usd=CALL_BUDGET_USD,
        effort="low",
        env=ENV,
    )


async def _only_the_answer(data: Any, _tool_use_id: str | None, _context: Any) -> Any:
    """PreToolUse, fail closed: a card call may only hand back its structured answer."""
    allow = data.get("tool_name") == STRUCTURED_OUTPUT
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow" if allow else "deny",
            "permissionDecisionReason": "the answer" if allow else "a card call has no tools",
        }
    }


async def card_record(
    pack: EvidencePack,
    *,
    store: Path,
    db: relate.Connection,
    catalog: Catalog,
    settings: AgentSettings,
    backend: Backend,
) -> SessionRecord:
    """Make the card's one call and record it as a session whose tool calls are the pack."""
    prompt = pack.prompt()
    result: Any = None
    async for message in backend(prompt, card_options(settings)):
        if isinstance(message, ResultMessage):
            result = message
    if result is None:
        msg = "the card call ended without a result"
        raise RuntimeError(msg)
    report, report_error = _report(result.structured_output)
    calls = [call.model_copy(deep=True) for call in pack.calls]
    diagnosis = resolve(
        report, calls, {}, db, catalog, question=prompt, model=settings.model, report_error=report_error
    )
    horizon = store_horizon(db, catalog)
    usage: dict[str, Any] = result.usage or {}
    return SessionRecord(
        id="card-" + hashlib.sha256(pack.card["id"].encode()).hexdigest()[:12],
        question_id=None,
        question=prompt,
        model=settings.model,
        prompt_hash=prompt_hash(prompt, settings.model, CARD_SYSTEM),
        store=store_label(store),
        explore=False,
        created_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        as_of=None if horizon is None else horizon.last_day.isoformat(),
        sdk_version=claude_agent_sdk.__version__,
        tool_calls=calls,
        estimates=[],
        report=report,
        report_error=report_error,
        diagnosis=diagnosis,
        usage=Usage(
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            cache_read_tokens=int(usage.get("cache_read_input_tokens", 0)),
            cache_creation_tokens=int(usage.get("cache_creation_input_tokens", 0)),
            cost_usd=result.total_cost_usd,
            duration_ms=int(result.duration_ms or 0),
            duration_api_ms=int(result.duration_api_ms or 0),
            num_turns=int(result.num_turns or 0),
        ),
        stop_reason=result.subtype,
    )


def _report(structured: Any) -> tuple[AgentReport | None, str | None]:
    if structured is None:
        return None, "the model returned no structured output"
    try:
        return AgentReport.model_validate(structured), None
    except ValueError as exc:
        return None, f"structured output did not validate: {exc}"


def grade(record: SessionRecord, pack: EvidencePack) -> str | None:
    """Why the call's text cannot go on the card, or None when it can."""
    if record.report is None:
        return f"the model gave no answer: {record.report_error}"
    findings = record.diagnosis.findings
    if len(findings) != 1:
        return f"the answer holds {len(findings)} findings, not one"
    finding = findings[0]
    stated = _numbers(f"{finding.claim} {finding.recommended_action}")
    held = _numbers(pack.prompt())
    problems = (
        (not finding.backed, "it cites no fact of the evidence pack"),
        (
            bool(finding.unknown_ids),
            f"it names ids the graph does not hold: {', '.join(finding.unknown_ids)}",
        ),
        (
            pack.card["finding"]["id"] not in (*finding.fault_ids, *finding.entity_ids),
            "it does not name the card's finding",
        ),
        (not finding.recommended_action.strip(), "it recommends no action"),
        (
            bool(stated - held),
            f"it states numbers the evidence does not hold: {', '.join(sorted(stated - held))}",
        ),
    )
    return next((problem for broken, problem in problems if broken), None)


def _numbers(text: str) -> set[str]:
    """The numbers a text states, thousands separators dropped, so 1,234 and 1234 are one number."""
    return {match.replace(",", "") for match in _NUMBER.findall(text)}


async def explain(
    card: InboxCard,
    *,
    store: Path,
    db: relate.Connection,
    catalog: Catalog,
    executor: Executor,
    settings: AgentSettings,
    backend: Backend | None,
    budget: Budget,
    today: dt.date,
) -> CardText:
    """One card's text: the graded answer of one model call, or the fallback card with the reason."""
    if backend is None:
        return fallback(card, "no model is configured")
    if not budget.allows(today):
        return fallback(card, f"the day's model budget (USD {budget.cap_usd:.2f}) is spent")
    pack = await evidence_pack(card, catalog=catalog, executor=executor)
    if not any(fact.row_count for fact in pack.facts):
        return fallback(card, "no evidence query returned rows")
    try:
        record = await card_record(
            pack, store=store, db=db, catalog=catalog, settings=settings, backend=backend
        )
    except Exception as exc:  # any failure of the call leaves the card as code wrote it
        return fallback(card, f"the model call failed: {exc}")
    budget.spent_usd += record.usage.cost_usd or 0.0
    problem = grade(record, pack)
    if problem is not None:
        return fallback(card, problem, record=record)
    finding = record.diagnosis.findings[0]
    chips = [chip for chip in card["evidence"] if any(f.query_id == chip["query"] for f in pack.facts)]
    return CardText(
        card["id"],
        "model",
        finding.claim,
        finding.recommended_action,
        chips,
        record.usage.cost_usd,
        None,
        record,
    )
