"""The recording plan, what it will cost, and the run that records it within its caps.

``recordings.yaml`` lists every session the committed stores carry and what people did after
each answer. :func:`check_plan` holds it to the stores before anything is spent: each store holds
the site the plan names, each card exists, each command falls inside the data of a store that
holds its card, and each capability a session must show is one the catalogue offers.

**The estimate.** A session's cost follows what its tools return: the prompt cache is written
with every result and read on every later turn, and the answer grows with what it read. Fitted
on the six sessions recorded on 2026-11-25 (:data:`REFERENCE`), the cost is :func:`usd_per_char`
times the characters the tools return, the ``list_queries`` listing included. A planned session
is expected to read what its reference read (the same question asked before), the golden calls
of its hotel question plus :data:`LOOK_AROUND`, or the references' mean; Explore adds the
schema it reads first.

**The caps.** Each session runs under the SDK's budget cap (``--session-cap``), which ends it
after the turn that crosses the cap. A session starts only while what was spent plus one session
cap fits under ``--total-cap``, so the run's hard maximum is the total cap plus one turn
(:func:`one_turn_past_cap`).

**Resuming.** A session is done when its saved record was asked of the same store, with the same
question, model and Explore setting, under today's prompt (its prompt hash). A run stops on the
first error and starts again where it stopped; nothing done is paid for twice. A recording made
under another prompt is not the plan's session, and the dry run lists it as to record.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import relate
import yaml
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from barid.agent.approvals import Approval, Approvals, FollowUp, claim_digest, load_approvals, resolve_card
from barid.agent.commands import Scope, parse
from barid.agent.cost import PRICES_SOURCE, SIDE_CALL_USD, price_of, tokens_cost, turn_ceiling
from barid.agent.diagnosis import output_schema
from barid.agent.guard import Guard
from barid.agent.horizon import Horizon, store_horizon
from barid.agent.prompt import prompt_hash, system_prompt
from barid.agent.session import MODEL_ROWS_CHARS, SessionRecord, Usage, load_session, save_session
from barid.agent.settings import ALLOWED_MODELS, AgentSettings
from barid.agent.tools import (
    ENHANCED_SCHEMA_DESCRIPTION,
    ENHANCED_SCHEMA_INPUT,
    ESTIMATE_DESCRIPTION,
    ESTIMATE_INPUT,
    LIST_DESCRIPTION,
    LIST_INPUT,
    SEARCH_DESCRIPTION,
    SEARCH_INPUT,
    WHATIF_DESCRIPTION,
    WHATIF_INPUT,
    Toolbox,
)
from barid.catalog import Catalog

__all__ = [
    "CAPABILITIES",
    "PLAN",
    "Plan",
    "PlanError",
    "PlannedSession",
    "Run",
    "Step",
    "cache_measurement",
    "card_findings",
    "check_plan",
    "estimate",
    "finding_for_card",
    "follow_ups",
    "load_plan",
    "one_turn_past_cap",
    "question_of",
    "record_plan",
    "report_markdown",
    "shows",
    "usd_per_char",
]

PLAN = Path(__file__).with_name("recordings.yaml")
QUESTION_FILES = (Path(__file__).with_name("questions.yaml"), Path(__file__).with_name("golden_hotel.yaml"))

Capability = Literal[
    "search",
    "affected",
    "similar_days",
    "estimate",
    "outcome",
    "shared_cause",
    "explore",
    "connection",
    "memory",
    "whatif",
]


def _query(query_id: str) -> Callable[[SessionRecord], bool]:
    """The trace ran ``query_id`` and kept the digest of its rows, which replay checks."""
    return lambda r: any(
        c.query_id == query_id and c.decision == "allow" and not c.error and c.digest is not None
        for c in r.tool_calls
    )


def _tool(name: str) -> Callable[[SessionRecord], bool]:
    """The trace called the tool and kept the digest of its result, which replay checks."""
    return lambda r: any(
        c.tool.rsplit("__", 1)[-1] == name and c.decision == "allow" and not c.error and c.digest is not None
        for c in r.tool_calls
    )


def _explored(record: SessionRecord) -> bool:
    """A free statement Explore vetted (Relate's EXPLAIN) ran and kept its rows' digest."""
    return any(
        c.explore and c.decision == "allow" and not c.error and c.digest is not None
        for c in record.tool_calls
    )


def repaired(record: SessionRecord) -> bool:
    """A free statement refused, by Explore's guards or by Relate when it ran, then a later one that ran."""
    refused = [c.n for c in record.tool_calls if c.explore and (c.decision == "deny" or c.error)]
    return bool(refused) and any(
        c.explore and c.decision == "allow" and not c.error and c.n > refused[0] for c in record.tool_calls
    )


CAPABILITIES: dict[str, tuple[str | None, Callable[[SessionRecord], bool], str]] = {
    "search": (
        None,
        lambda r: _tool("search")(r) or _query("agent_search")(r),
        "found an id by its everyday name (search)",
    ),
    "affected": (
        "agent_affected",
        lambda r: _query("agent_affected")(r) or _query("fdd_blast_radius")(r),
        "walked the supply chain (agent_affected, or fdd_blast_radius upstream from faulty zones)",
    ),
    "similar_days": (
        "agent_similar_days",
        _query("agent_similar_days"),
        "found days like this in the vector index (agent_similar_days)",
    ),
    "estimate": (None, _tool("estimate_saving"), "took a saving from estimate_saving"),
    "outcome": ("mv_outcomes", _query("mv_outcomes"), "quoted a measured M&V Outcome (mv_outcomes)"),
    "shared_cause": (
        "fdd_shared_cause",
        _query("fdd_shared_cause"),
        "named a shared cause (fdd_shared_cause)",
    ),
    "explore": (None, _explored, "answered with a free statement Explore vetted and ran"),
    "connection": ("agent_connection", _query("agent_connection"), "connected two things (agent_connection)"),
    "memory": (
        "agent_memory_trail",
        lambda r: _query("agent_memory_trail")(r) or _query("agent_feedback_in_force")(r),
        "read why a card is quiet from the people's notes (agent_memory_trail)",
    ),
    "whatif": (
        None,
        lambda r: _tool("whatif_preview")(r) or _query("agent_whatif_preview")(r),
        "quoted the twin's preview of a fix (whatif_preview, or the stored one by agent_whatif_preview)",
    ),
}
"""Each capability: the catalogue entry it needs (None: a tool), its test on a trace, and what it shows."""


def shows(record: SessionRecord, capability: str) -> bool:
    """Whether ``record``'s trace shows ``capability``."""
    return CAPABILITIES[capability][1](record)


class PlanError(ValueError):
    """The plan does not match the stores, or a run cannot go on."""


class Step(BaseModel):
    """What a person did after an answer: one command, applied by the store build."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    kind: Literal["approve", "expect", "confirm", "note", "retract"]
    role: str
    at: AwareDatetime
    card: str | None = None
    note: str | None = None
    """For retract: the id of the note step it retracts."""
    reason: str | None = None
    scope: Scope | None = None
    review_at: dt.date | None = None
    valid_to: AwareDatetime | None = None
    rule_ids: list[str] | None = None
    work_order: str | None = None
    applied_on: dt.date | None = None
    """For approve: the day the work began under ``work_order``; its M&V Outcome grades the approval."""

    @model_validator(mode="after")
    def _fits(self) -> Step:
        if (self.kind == "retract") != (self.note is not None) or (self.kind == "retract") == (
            self.card is not None
        ):
            msg = f"{self.id}: a retract names the note it retracts, every other step names a card"
            raise ValueError(msg)
        if self.applied_on is not None and (self.kind != "approve" or self.work_order is None):
            msg = f"{self.id}: applied_on belongs to an approve with a work_order"
            raise ValueError(msg)
        if self.applied_on is None:
            parse(self.payload())
        return self

    @property
    def graded(self) -> bool:
        """An approval under a work order from a given day: graded by that work order's M&V Outcome."""
        return self.applied_on is not None

    def payload(self) -> dict[str, Any]:
        """The command, as :mod:`barid.agent.commands` takes it."""
        data: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "target": f"F-{self.note}" if self.note else self.card,
            "role": self.role,
            "at": self.at.isoformat(timespec="seconds"),
            "reason": " ".join(self.reason.split()) if self.reason else None,
            "scope": self.scope,
            "review_at": self.review_at.isoformat() if self.review_at else None,
            "valid_to": self.valid_to.isoformat(timespec="seconds") if self.valid_to else None,
            "rule_ids": self.rule_ids,
            "work_order": self.work_order,
        }
        return {k: v for k, v in data.items() if v is not None}


class PlannedSession(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,40}$")
    site: str
    store: str
    role: str = Field(pattern=r"^[a-z]+(-[a-z]+)*$")
    question: str | None = None
    explore: bool = False
    shows: list[Capability]
    card: str | None = None
    says: list[str] = Field(default_factory=list[str])
    """Words the answer must hold (any case), such as the label of a simulated figure."""
    after: list[Step] = Field(default_factory=list[Step])


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    session_cap_usd: float = Field(gt=0)
    total_cap_usd: float = Field(gt=0)
    standing: list[Step] = Field(default_factory=list[Step])
    """Notes people left on cards before any recorded answer (session-less follow-ups)."""
    sessions: list[PlannedSession]

    @model_validator(mode="after")
    def _whole(self) -> Plan:
        ids = [s.id for s in self.sessions]
        steps = [*self.standing, *(step for s in self.sessions for step in s.after)]
        if any(step.graded for step in self.standing):
            msg = "a standing command is no graded approval: no session's finding backs it"
            raise ValueError(msg)
        if len(set(ids)) != len(ids) or len({s.id for s in steps}) != len(steps):
            msg = "session ids and step ids must be unique"
            raise ValueError(msg)
        if self.total_cap_usd < self.session_cap_usd:
            msg = "the total cap must allow at least one session"
            raise ValueError(msg)
        earlier: dict[str, Step] = {}
        for step in sorted(steps, key=lambda s: s.at):
            if step.note is not None and (step.note not in earlier or earlier[step.note].kind == "retract"):
                msg = f"{step.id} retracts {step.note}, which is not an earlier note"
                raise ValueError(msg)
            earlier[step.id] = step
        for site in sorted({s.site for s in self.sessions}):
            shown = {c for s in self.sessions if s.site == site for c in s.shows}
            if missing := sorted({"search", "affected", "similar_days", "explore"} - shown):
                msg = f"no session on {site} shows {', '.join(missing)}"
                raise ValueError(msg)
        return self


def load_plan(path: Path = PLAN) -> Plan:
    try:
        return Plan.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        msg = f"{path}: {exc}"
        raise PlanError(msg) from exc


def question_of(session: PlannedSession, files: Iterable[Path] = QUESTION_FILES) -> str:
    """The text the session asks: its own, or its evaluation or golden question's, verbatim."""
    if session.question is not None:
        return " ".join(session.question.split())
    for path in files:
        for item in cast("list[dict[str, Any]]", yaml.safe_load(path.read_text(encoding="utf-8"))):
            if item.get("id") == session.id:
                return " ".join(str(item["question"]).split())
    msg = f"{session.id}: no question in the plan, questions.yaml or golden_hotel.yaml"
    raise PlanError(msg)


# --- The stores -----------------------------------------------------------------------------------

_SITES = "MATCH (s:Site) RETURN s.id AS id ORDER BY id LIMIT 10"
_CARD = (
    "MATCH (c:InboxItem {id: $card}) OPTIONAL MATCH (c)-[:RAISED_FOR]->(r:Finding) "
    "OPTIONAL MATCH (c)-[:COVERS]->(f:Finding) "
    "RETURN c.state AS state, collect(DISTINCT r.id) AS raised, collect(DISTINCT f.id) AS covered LIMIT 1"
)
_RULES = "MATCH (r:Rule) WHERE r.id IN $ids RETURN collect(r.id) AS ids"


@dataclass(frozen=True, slots=True)
class StoreFacts:
    path: Path
    sites: frozenset[str]
    horizon: Horizon | None
    listing_chars: int


def _facts(path: Path, catalog: Catalog) -> StoreFacts:
    db = relate.connect(str(path), read_only=True)
    try:
        sites = frozenset(str(r["id"]) for r in db.execute(_SITES).fetchall())
        listing = Toolbox(db=db, guard=Guard(catalog)).list_queries()
        return StoreFacts(
            path, sites, store_horizon(db, catalog), len(json.dumps(listing, ensure_ascii=False))
        )
    finally:
        db.close()


_FINDINGS = """
MATCH (f:Finding {rule_id: $rule})-[:ON]->(:Addressable {id: $unit})
RETURN f.id AS id
ORDER BY id DESC
LIMIT 1000
"""


def card_findings(db: relate.Connection, card: str) -> tuple[str, list[str]] | None:
    """A card's state and its findings, the one it is raised for first; None when it is absent.

    ``card`` is an id or a ``C-<rule>:<unit>`` reference (:func:`barid.agent.approvals.resolve_card`).
    A store with no judgments yet has no card for a finding that has ended (the inbox cards an
    ended finding once a judgment is about it), so a reference with no card gives the state
    ``"none"`` and the findings of that rule on that unit, newest first: what a recording is
    checked against before it exists, and the card it will be raised for after the rebuild.
    """
    resolved = resolve_card(db, card)
    if resolved is None:
        if card.count(":") != 1:
            return None
        rule, unit = card.removeprefix("C-").split(":")
        found = [str(r["id"]) for r in db.execute(_FINDINGS, {"rule": rule, "unit": unit}).fetchall()]
        return ("none", found) if found else None
    rows = db.execute(_CARD, {"card": resolved}).fetchall()
    if not rows:
        return None
    raised = [str(f) for f in rows[0]["raised"]]
    return str(rows[0]["state"]), raised + sorted(str(f) for f in rows[0]["covered"] if str(f) not in raised)


def finding_for_card(record: SessionRecord, findings: Sequence[str]) -> int | None:
    """The number (from 1) of the session's finding whose judgment the build takes for the card.

    ``findings`` are the card's, the one it is raised for first (:func:`card_findings`). A card of
    one finding is explained by a judgment about that finding. A card that groups findings is
    explained as the build does it (:func:`barid.agent.inbox._cause_draft`): by the judgment about
    the most of them; on a tie the one about the finding the card is raised for, then the one about
    the earliest of them. Only a finding of the session that recommends an action counts.
    """
    acting = [
        (n, {*f.fault_ids, *f.entity_ids})
        for n, f in enumerate(record.diagnosis.findings, start=1)
        if f.recommended_action.strip()
    ]
    told: dict[str, int] = {}
    for fault in sorted(findings, key=lambda f: (f.rsplit(":", 1)[-1], f)):
        cited = next((n for n, ids in acting if fault in ids), None)
        if cited is not None:
            told[fault] = cited
    if not told:
        return None
    count = Counter(told.values())
    most = max(count.values())
    lead = told.get(findings[0])
    if lead is not None and count[lead] == most:
        return lead
    return next(n for n in told.values() if count[n] == most)


def check_plan(plan: Plan, catalog: Catalog, *, root: Path) -> tuple[list[str], dict[str, StoreFacts]]:
    """What in the plan the stores and the catalogue contradict, and what each store holds."""
    problems: list[str] = []
    stores: dict[str, StoreFacts] = {}
    for store in sorted({s.store for s in plan.sessions}):
        path = root / store
        if not path.exists():
            problems.append(f"store {store} does not exist")
            continue
        stores[store] = _facts(path, catalog)
    known = {q.id for q in catalog}
    for session in plan.sessions:
        facts = stores.get(session.store)
        try:
            question_of(session)
        except PlanError as exc:
            problems.append(str(exc))
        if facts is None:
            continue
        if session.site not in facts.sites:
            problems.append(f"{session.id}: {session.store} holds {sorted(facts.sites)}, not {session.site}")
        for capability in session.shows:
            needed = CAPABILITIES[capability][0]
            if needed is not None and needed not in known:
                problems.append(f"{session.id}: {capability} needs catalogue entry {needed}, which is absent")
        targets = [session.card] if session.card else []
        targets += [s.card for s in session.after if s.card]
        for card in dict.fromkeys(targets):
            problems += _card_problems(session, card, stores, root)
    for step in plan.standing:
        if step.card is None:
            continue  # a retract: the plan checks it follows its note
        if not any(_reaches(facts, str(step.card), step.at.date()) for facts in stores.values()):
            problems.append(
                f"standing note {step.id}: no store holds {step.card} with data to {step.at.date()}"
            )
    return problems, stores


def _reaches(facts: StoreFacts, card: str, day: dt.date) -> bool:
    if facts.horizon is None or day > facts.horizon.last_day:
        return False
    db = relate.connect(str(facts.path), read_only=True)
    try:
        return card_findings(db, card) is not None
    finally:
        db.close()


def _card_problems(
    session: PlannedSession, card: str, stores: Mapping[str, StoreFacts], root: Path
) -> list[str]:
    """A card must be in a store of the session's site; a step on it must fall inside that store's data."""
    holders: list[tuple[StoreFacts, str]] = []
    for facts in stores.values():
        if session.site not in facts.sites:
            continue
        db = relate.connect(str(facts.path), read_only=True)
        try:
            found = card_findings(db, card)
            rules = {r for s in session.after if s.card == card for r in s.rule_ids or []}
            known = set(db.execute(_RULES, {"ids": sorted(rules)}).fetchall()[0]["ids"] or [])
        finally:
            db.close()
        if found is not None:
            holders.append((facts, found[0]))
            if missing := sorted(rules - known):
                return [f"{session.id}: rules {missing} are not in {facts.path.relative_to(root)}"]
    if not holders:
        return [f"{session.id}: card {card} is in no store of {session.site}"]
    problems: list[str] = []
    for step in (s for s in session.after if s.card == card):
        last = [f.horizon.last_day for f, _ in holders if f.horizon is not None]
        if not any(step.at.date() <= day for day in last):
            problems.append(
                f"{session.id}: {step.id} at {step.at.date()} is after the data of every store with {card}"
            )
    return problems


# --- The estimate --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reference:
    """One recorded session the estimate is fitted on: what its tools returned and what it cost."""

    session: str
    tool_chars: int
    """Characters of the results its calls returned, the listing aside, at today's stores."""
    input_tokens: int
    output_tokens: int
    cache_write: int
    cache_read: int
    wrote_prefix: bool = False
    """Whether it wrote the shared prompt prefix to the cache (the first of the run) or read it."""


REFERENCE_LISTING_CHARS = 25_326
"""The ``list_queries`` listing the reference sessions were shown (14 entries)."""
REFERENCE_MODEL = "claude-opus-5-5"
REFERENCE = (
    Reference("flagship", 46_257, 12, 6_515, 40_009, 117_694),
    Reference("s1", 37_791, 16, 6_596, 38_033, 140_298, wrote_prefix=True),
    Reference("s2", 31_990, 14, 7_317, 32_295, 114_120),
    Reference("s3", 18_020, 14, 4_213, 23_652, 108_254),
    Reference("s4", 21_792, 12, 5_003, 26_039, 90_950),
    Reference("s5", 13_114, 12, 3_706, 20_605, 81_799),
)
"""The six sessions recorded on 2026-11-25 with claude-opus-5-5 (their usage blocks, and the length
of their calls' results re-run on the end-2025 snapshot). They ran back to back on one store between
14:54 and 14:59 UTC, s1 first, so s1 wrote the prompt prefix to the cache and the others read it."""
REFERENCE_PREFIX_CHARS = 11_548
"""The campus prompt prefix (:func:`prefix_chars`) as it is today, standing in for the one the
references were sent."""

GOLDEN_CHARS = {"h1": 80_432, "h2": 5_280, "h3": 20_876, "h4": 40_670, "h5": 81_572, "h6": 43_017}
"""What the golden calls of each hotel question return on the hotel store, each result cut to
:data:`~barid.agent.session.MODEL_ROWS_CHARS` as the model sees it (measured 2026-12-06)."""
LOOK_AROUND = 15_000
"""The results a session reads beyond a golden question's minimal calls (a fault's detail, a
search, the schema): about half the references' mean."""
EXPLORE_CHARS = 8_000
"""What Explore reads first: the enhanced schema (3,857 characters for the hotel's riser question)
and a refused statement with its repair."""
CHARS_PER_TOKEN = 2.0
"""Result JSON (ids, numbers, timestamps) runs at about two characters a token; fewer characters
per token means more tokens, so the bound below takes the low end."""
PARALLEL_RESULTS = 4
"""The most results one turn is assumed to take in at once (the references made one call a turn)."""


def reference_cost(r: Reference) -> float:
    return (
        tokens_cost(
            REFERENCE_MODEL,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            cache_write=r.cache_write,
            cache_read=r.cache_read,
        )
        + SIDE_CALL_USD
    )


def prefix_cost(model: str, chars: int, *, first: bool) -> float:
    """The prompt prefix's cost: written to the cache by the first session of a group, read by the rest."""
    price = price_of(model)
    return chars / CHARS_PER_TOKEN * (price.cache_write if first else price.cache_read) / 1_000_000


def usd_per_char() -> float:
    """Least squares through the origin: session cost, the prompt prefix aside, against the
    characters its tools returned."""
    xs = [r.tool_chars + REFERENCE_LISTING_CHARS for r in REFERENCE]
    ys = [
        reference_cost(r) - prefix_cost(REFERENCE_MODEL, REFERENCE_PREFIX_CHARS, first=r.wrote_prefix)
        for r in REFERENCE
    ]
    return sum(x * y for x, y in zip(xs, ys, strict=True)) / sum(x * x for x in xs)


def _reads(session: PlannedSession) -> int:
    """The characters a planned session's tools are expected to return, the listing aside."""
    mean = round(sum(r.tool_chars for r in REFERENCE) / len(REFERENCE))
    by_id = {r.session: r for r in REFERENCE}
    if session.id in GOLDEN_CHARS:
        reads = GOLDEN_CHARS[session.id] + LOOK_AROUND
    elif session.id in by_id and session.question is None:
        reads = by_id[session.id].tool_chars
    else:
        reads = mean
    return reads + (EXPLORE_CHARS if session.explore else 0)


def estimate(
    session: PlannedSession, *, listing_chars: int, model: str, prefix: Prefix | None = None
) -> float:
    """The expected cost of one session at ``model``'s prices (the references are Opus 5.5).

    With ``prefix``, the prompt prefix the session shares with its group: written to the cache by
    the first session of the group and read by the others.
    """
    scale = price_of(model).cache_write / price_of(REFERENCE_MODEL).cache_write
    shared = 0.0 if prefix is None else prefix_cost(model, prefix.chars, first=prefix.first)
    return usd_per_char() * (listing_chars + _reads(session)) * scale + shared


RELATE_TOOLS_CHARS = 2_000
"""The definitions of Relate's two MCP tools the session may call (read_cypher, get_schema), which
this code does not hold: an allowance."""


@dataclass(frozen=True, slots=True)
class Prefix:
    """What sessions of one group send before their question: the system prompt and the tools."""

    key: tuple[str, bool]
    """The store and the Explore setting: the system prompt is a function of the two."""
    chars: int
    first: bool
    """Whether this session is the first of its group to be recorded in the run."""


def prefix_chars(system: str) -> int:
    """The characters before the question: the system prompt, Barid's tool definitions, the answer's
    schema and an allowance for Relate's tools."""
    definitions = [
        (LIST_DESCRIPTION, LIST_INPUT),
        (ESTIMATE_DESCRIPTION, ESTIMATE_INPUT),
        (SEARCH_DESCRIPTION, SEARCH_INPUT),
        (ENHANCED_SCHEMA_DESCRIPTION, ENHANCED_SCHEMA_INPUT),
        (WHATIF_DESCRIPTION, WHATIF_INPUT),
    ]
    schema = json.dumps([definitions, output_schema()], ensure_ascii=False)
    return len(system) + len(schema) + RELATE_TOOLS_CHARS


def one_turn_past_cap(model: str) -> float:
    """The most the turn that crosses a cap can cost: :data:`PARALLEL_RESULTS` full results written
    to the cache, the largest context read from it, and the output limit written out."""
    new = round(PARALLEL_RESULTS * MODEL_ROWS_CHARS / CHARS_PER_TOKEN)
    return turn_ceiling(model, context_tokens=150_000, new_tokens=new)


# --- The run -------------------------------------------------------------------------------------


@dataclass(slots=True)
class Row:
    session: PlannedSession
    question: str
    expected: float
    done: bool
    model: str
    """The model the session is recorded on: its record's when done (a promoted session keeps its
    own), else the plan's."""
    first_of_group: bool = False
    cost: float | None = None


@dataclass(slots=True)
class Run:
    """What a run planned, recorded and spent."""

    rows: list[Row]
    session_cap: float
    total_cap: float
    hard_maximum: float
    recorded: list[str] = field(default_factory=list[str])
    not_started: list[str] = field(default_factory=list[str])
    spent: float = 0.0
    listing_chars: int = 0
    """The longest ``list_queries`` listing among the plan's stores, in characters."""

    @property
    def expected(self) -> float:
        return sum(r.expected for r in self.rows if not r.done)


Runner = Callable[..., Any]
"""``run_session``'s signature: (question, *, store, db, catalog, settings, question_id) -> record."""


def _system(session: PlannedSession, facts: StoreFacts) -> str:
    site = next(iter(facts.sites)) if len(facts.sites) == 1 else session.site
    return system_prompt(facts.horizon, explore=session.explore, site=site)


def _done(session: PlannedSession, question: str, facts: StoreFacts, sessions: Path) -> SessionRecord | None:
    """The session's record when it was asked of the planned store, with the planned question and
    Explore setting, under today's prompt, on any allowed model (a promoted rehearsal keeps its own)."""
    path = sessions / f"{session.id}.json"
    if not path.exists():
        return None
    try:
        record = load_session(path)
    except ValueError:
        return None
    same = (
        record.store == session.store
        and record.explore == session.explore
        and record.model in ALLOWED_MODELS
        and record.prompt_hash == prompt_hash(question, record.model, _system(session, facts))
    )
    return record if same else None


def plan_rows(
    plan: Plan, stores: Mapping[str, StoreFacts], *, sessions: Path, only: Sequence[str] | None = None
) -> list[Row]:
    """The planned sessions in the order they run: grouped by store and Explore setting, so the
    sessions that send the same prompt prefix run back to back and share its cache."""
    chosen = [s for s in plan.sessions if not only or s.id in only]
    groups = list(dict.fromkeys((s.store, s.explore) for s in chosen))
    ordered = sorted(chosen, key=lambda s: groups.index((s.store, s.explore)))
    rows: list[Row] = []
    started: set[tuple[str, bool]] = set()
    for session in ordered:
        question = question_of(session)
        facts = stores[session.store]
        record = _done(session, question, facts, sessions)
        key = (session.store, session.explore)
        first = record is None and key not in started
        if record is None:
            started.add(key)
        prefix = Prefix(key, prefix_chars(_system(session, facts)), first)
        model = plan.model if record is None else record.model
        cost = estimate(session, listing_chars=facts.listing_chars, model=model, prefix=prefix)
        rows.append(Row(session, question, cost, record is not None, model, first))
    return rows


def record_plan(
    plan: Plan,
    *,
    root: Path,
    sessions: Path,
    session_cap: float,
    total_cap: float,
    only: Sequence[str] | None = None,
    dry_run: bool,
    consent: Callable[[Run], bool],
    say: Callable[[str], None],
    runner: Runner | None = None,
    catalog: Catalog,
) -> Run:
    """Plan the run, print it, and (unless ``dry_run`` or refused) record each session not yet done.

    ``consent`` is asked once, after the plan and its costs are printed and before the first call.
    """
    if unknown := sorted(set(only or ()) - {s.id for s in plan.sessions}):
        msg = f"no session {', '.join(unknown)} in the plan"
        raise PlanError(msg)
    if not 0 < session_cap <= total_cap:
        msg = f"the session cap {session_cap} must be positive and within the total cap {total_cap}"
        raise PlanError(msg)
    problems, stores = check_plan(plan, catalog, root=root)
    if problems:
        raise PlanError("the plan does not match the stores:\n  " + "\n  ".join(problems))
    run = Run(
        plan_rows(plan, stores, sessions=sessions, only=only),
        session_cap,
        total_cap,
        total_cap + one_turn_past_cap(plan.model),
        listing_chars=max(f.listing_chars for f in stores.values()),
    )
    for line in render(run, plan.model):
        say(line)
    todo = [r for r in run.rows if not r.done]
    if dry_run or not todo:
        say("Dry run: nothing was recorded." if dry_run else "Every planned session is recorded.")
        return run
    if not consent(run):
        say("Not recorded: no consent.")
        return run
    if runner is None:
        from barid.agent.runner import run_session  # noqa: PLC0415 - the SDK is slow to import

        runner = run_session
    records: list[SessionRecord] = []
    for row in todo:
        if run.spent + session_cap > total_cap:
            run.not_started = [r.session.id for r in todo if r.session.id not in run.recorded]
            say(
                f"Stopped before {row.session.id}: {usd(run.spent)} spent; "
                "one more session could pass the total cap."
            )
            break
        record = _record_one(row, plan, root=root, catalog=catalog, cap=session_cap, runner=runner)
        save_session(record, sessions)
        records.append(record)
        row.cost = record.usage.cost_usd or 0.0
        run.spent += row.cost
        run.recorded.append(row.session.id)
        say(
            f"{row.session.id}: {len(record.diagnosis.findings)} findings, {len(record.tool_calls)} calls, "
            f"{record.stop_reason}, ${row.cost:.4f} (run {usd(run.spent)})"
        )
    if records:
        say("Prompt cache, as the API returned it:")
        for line in cache_measurement(records):
            say(f"  {line}")
    return run


def _input_tokens(usage: Usage) -> str:
    total = usage.input_tokens + usage.cache_creation_tokens + usage.cache_read_tokens
    share = 0.0 if total == 0 else 100 * usage.cache_read_tokens / total
    return (
        f"{usage.input_tokens:>9,} {usage.cache_creation_tokens:>9,} {usage.cache_read_tokens:>10,} "
        f"{share:>7.1f} %"
    )


def cache_measurement(records: Sequence[SessionRecord]) -> list[str]:
    """The prompt cache's hit rate, measured: per session, the input tokens the API returned
    (uncached, written to the cache, read from it) and the first turn's read, then one total line.

    A session after the first of its group (same store, same Explore setting) that shares the
    group's prefix reads about the prefix's tokens on its first turn; 0 there means it did not.
    """
    lines = [
        f"{'session':<17} {'uncached':>9} {'written':>9} {'read':>10} {'read %':>9}  first turn read",
    ]
    for record in records:
        first = record.usage.first_turn_cache_read
        lines.append(
            f"{record.id:<17} {_input_tokens(record.usage)}  {'-' if first is None else f'{first:,}'}"
        )
    total = Usage(
        input_tokens=sum(r.usage.input_tokens for r in records),
        cache_creation_tokens=sum(r.usage.cache_creation_tokens for r in records),
        cache_read_tokens=sum(r.usage.cache_read_tokens for r in records),
    )
    lines.append(f"{'total':<17} {_input_tokens(total)}  over {len(records)} sessions")
    return lines


def _record_one(
    row: Row, plan: Plan, *, root: Path, catalog: Catalog, cap: float, runner: Runner
) -> SessionRecord:
    path = root / row.session.store
    db = relate.connect(str(path), read_only=True)
    try:
        settings = AgentSettings(model=plan.model, max_budget_usd=cap, explore=row.session.explore)
        record = asyncio.run(
            runner(
                row.question,
                store=path,
                db=db,
                catalog=catalog,
                settings=settings,
                question_id=row.session.id,
            )
        )
    finally:
        db.close()
    return cast("SessionRecord", record).model_copy(update={"store": row.session.store})


def usd(amount: float) -> str:
    """Dollars to the cent, or to a hundredth of a cent under ten cents (a cheap model's figures)."""
    return f"${amount:.2f}" if amount >= 0.1 else f"${amount:.4f}"


def render(run: Run, model: str) -> list[str]:
    """The plan as the person running it reads it before anything is spent, in the order it runs."""
    head = (
        f"{'session':<17} {'site':<13} {'role':<17} {'explore':<7} {'shows':<28} {'model':<18} "
        f"{'expected':>8}  status"
    )
    lines = [head]
    for row in run.rows:
        s = row.session
        cost = usd(row.expected)
        status = (
            "done"
            if row.done
            else "to record" + (" (writes the shared prefix)" if row.first_of_group else "")
        )
        lines.append(
            f"{s.id:<17} {s.site:<13} {s.role:<17} {'yes' if s.explore else 'no':<7} "
            f"{', '.join(s.shows) or '-':<28} {row.model:<18} {cost:>8}  {status}"
        )
    todo = sum(1 for r in run.rows if not r.done)
    models = sorted({r.model for r in run.rows})
    lines += [
        "",
        f"Model: {model} for the sessions to record. To record: {todo} of {len(run.rows)}."
        + (f" Recorded on: {', '.join(models)}." if len(models) > 1 else ""),
        f"Expected: {usd(run.expected)}. Per-session cap: {usd(run.session_cap)}. "
        f"Total cap: {usd(run.total_cap)}.",
        f"Hard maximum: {usd(run.hard_maximum)} (the total cap plus one turn past it, at most "
        f"{usd(run.hard_maximum - run.total_cap)}).",
    ]
    return lines


def report_markdown(run: Run, plan: Plan, *, listing_chars: int) -> str:
    """``reports/agent/recording-plan.md``: the plan and its cost, as the dry run computes them."""
    rows = [
        f"| {r.session.id} | {r.session.site} | {r.session.store} | {r.session.role} | "
        f"{'yes' if r.session.explore else 'no'} | {', '.join(r.session.shows) or '-'} | "
        f"{r.session.card or '-'} | {r.model} | ${r.expected:.2f} |"
        for r in run.rows
    ]
    steps = [
        f"- {s.id}: {step.kind} by {step.role} at {step.at.isoformat(timespec='minutes')}"
        + (
            f" (work order {step.work_order} from {step.applied_on}, graded by its M&V Outcome)"
            if step.graded
            else ""
        )
        for s in plan.sessions
        for step in s.after
    ]
    standing = [
        f"- {step.kind} by {step.role} at {step.at.isoformat(timespec='minutes')} on {step.card}, before any "
        f"recorded answer: {step.reason}"
        for step in plan.standing
    ]
    past = run.hard_maximum - run.total_cap
    return "\n".join(
        [
            "# The recording plan and its cost",
            "",
            "Generated by `uv run barid agent record --dry-run --report reports/agent/recording-plan.md`",
            "from `src/barid/agent/recordings.yaml`; do not edit by hand. Nothing is spent until the",
            "person running `barid agent record` answers yes to the question it asks.",
            "",
            "## The sessions, in the order they run",
            "",
            "Sessions that send the same prompt prefix (the same store and Explore setting) run back to",
            "back, so the first writes the prefix to the prompt cache and the others read it.",
            "",
            "| session | site | store | role | Explore | must show | card its answer explains | model "
            "| expected |",
            "|---|---|---|---|---|---|---|---|---|",
            *rows,
            "",
            "## What people do after the answers",
            "",
            "Applied by the store build in time order (`src/barid/agent/approvals.yaml`).",
            "",
            *steps,
            "",
            *(
                ["Standing notes, in the stores before the recordings:", "", *standing, ""]
                if standing
                else []
            ),
            "## The cost",
            "",
            "| | |",
            "|---|---|",
            f"| Model | {plan.model}, one model for the run |",
            f"| Expected | ${sum(r.expected for r in run.rows):.2f} |",
            f"| Per-session cap | ${run.session_cap:.2f} |",
            f"| Total cap | ${run.total_cap:.2f} |",
            f"| Hard maximum | ${run.hard_maximum:.2f} |",
            "",
            f"Prices are list prices per million tokens, from {PRICES_SOURCE} (`src/barid/agent/cost.py`).",
            "The expected cost of a session follows the characters its tools return, fitted on six recorded",
            f"sessions at ${usd_per_char() * 1e6:.2f} per million characters on {REFERENCE_MODEL} and scaled",
            f"to the model's prices; the query listing is {listing_chars:,} characters. A session runs",
            "under the per-session cap and starts only while the spend plus one cap fits under the total",
            f"cap, so the run can pass the total cap by one turn at most (${past:.2f}: the output limit,",
            "four full results written to the cache and a full context read).",
            "",
            "With a Claude Code login the figures are list-price equivalents of the account's usage, not",
            "a bill.",
            "",
        ]
    )


# --- After the run --------------------------------------------------------------------------------


def follow_ups(
    plan: Plan, records: Mapping[str, SessionRecord], *, root: Path, graded_at: dt.datetime
) -> Approvals:
    """The approvals file the build applies: each graded approval keyed to the finding that explains
    its card, and every other step as a command."""
    approvals: list[Approval] = []
    commands = [FollowUp(session=None, command=parse(step.payload())) for step in plan.standing]
    for session in plan.sessions:
        for step in session.after:
            if not step.graded:
                commands.append(_follow_up(session, step, records.get(session.id), root=root))
                continue
            record = records.get(session.id)
            if record is None:
                msg = f"{step.id}: session {session.id} is not recorded"
                raise PlanError(msg)
            db = relate.connect(str(root / session.store), read_only=True)
            try:
                found = card_findings(db, str(step.card))
            finally:
                db.close()
            number = None if found is None else finding_for_card(record, found[1])
            if number is None:
                msg = f"{step.id}: no finding of {session.id} explains {step.card}; record the session again"
                raise PlanError(msg)
            approvals.append(
                Approval(
                    session=session.id,
                    finding=number,
                    claim=claim_digest(record.diagnosis.findings[number - 1].claim),
                    work_order=str(step.work_order),
                    by=step.role,
                    applied_on=cast("dt.date", step.applied_on),
                    approved_at=step.at,
                )
            )
    return Approvals(graded_at=graded_at, approvals=approvals, commands=commands)


def _follow_up(session: PlannedSession, step: Step, record: SessionRecord | None, *, root: Path) -> FollowUp:
    """A step as a command, with the session's finding about its card when one cites it."""
    command = parse(step.payload())
    if record is None or step.card is None:
        return FollowUp(session=session.id, command=command)
    db = relate.connect(str(root / session.store), read_only=True)
    try:
        found = card_findings(db, step.card)
    finally:
        db.close()
    number = None if found is None else finding_for_card(record, found[1])
    if number is None:
        return FollowUp(session=session.id, command=command)
    claim = claim_digest(record.diagnosis.findings[number - 1].claim)
    return FollowUp(session=session.id, finding=number, claim=claim, command=command)


def write_follow_ups(plan: Plan, sessions: Path, approvals_path: Path, *, root: Path) -> Approvals:
    """Rewrite ``approvals_path`` from the plan and the recorded sessions, keeping its grading time."""
    records = {p.stem: load_session(p) for p in sorted(sessions.glob("*.json"))}
    current = load_approvals(approvals_path)
    approvals = follow_ups(plan, records, root=root, graded_at=current.graded_at)
    approvals_path.write_text(_approvals_yaml(approvals), encoding="utf-8")
    return approvals


_HEADER = """\
# The committed approvals and the people's commands that followed the recorded answers, written
# by `barid agent record` from src/barid/agent/recordings.yaml. A store build applies them in time
# order with the times stated here, never the clock (barid.agent.approvals).
#
#   graded_at:  when the ledger is graded against the M&V Outcomes.
#   approvals:  a recommendation approved as a work order from a given day; the finding is named by
#               its number in the session's diagnosis and the digest of its claim.
#   commands:   approve, expect, confirm, note and retract on the cards the answers explain; a
#               command with no session is a standing note, left before any recorded answer.
"""


def _approvals_yaml(approvals: Approvals) -> str:
    data = approvals.model_dump(mode="json", exclude_none=True)
    for item in data.get("commands", []):
        item["command"] = {k: v for k, v in item["command"].items() if v is not None}
    return _HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
