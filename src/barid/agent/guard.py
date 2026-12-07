"""The catalogue guard: which tool calls the agent may make (ADR-006).

The model never writes Cypher of its own. ``read_cypher`` passes only when its statement is
a catalogue entry the agent may use, given by id or by exact text, with exactly the entry's
declared parameters, each of its declared type (front matter v2: kind, allowed values, range,
pattern); the guard then hands the server the catalogue's own text, with the statement budget
:data:`QUERY_TIMEOUT_S` in place of any the model sent. A full-text search string loses the
characters Relate 1.4's full-text parser rejects (quotes, parentheses, backslashes, a ``^``
that is not a boost) before it is sent. Everything else is denied with a message that says
what would have been allowed, so a denial teaches the model instead of stalling it.

Which entries the agent may use:

* kind ``catalog`` with an ``agent_``, ``fdd_`` or ``mv_`` id (the federated ``fl_`` queries
  read a different store);
* not marked ``audience: harness`` (those feed Barid's own code: severity lookup, entity
  checks, estimator inputs);
* not reading the agent's own judgments (Judgment, QueryRun and their relationships). The
  agent judges from the twin's facts and M&V's verified Outcomes, not from earlier
  judgments, and a session that read its own ledger could not be replayed once it grew;
* except memory's two reads (:data:`MEMORY_DOOR`): what people said about a card and why it is
  quiet. They share ABOUT with the judgments but read notes and the ledger events behind them,
  never a Judgment, and replay compares their rows with the ledger events masked
  (:func:`barid.agent.digest.ledger_free`). A note's text is a person's free text: the model
  reads it as data, cut to :data:`barid.agent.session.FIELD_CHARS`.

The explicit ``--explore`` mode also lets free statements through, under the same budget. The
server is read-only and runs ``--safe`` (bounded results) in every mode, and every such call is
flagged in the session record.
"""

from __future__ import annotations

import difflib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, cast

from barid.catalog import Catalog, Param, Query, normalise
from barid.schema import Label, Rel

__all__ = [
    "AGENT_PREFIXES",
    "ALLOWED_TOOLS",
    "BARID_TOOLS",
    "ENHANCED_SCHEMA",
    "ESTIMATE_SAVING",
    "GET_SCHEMA",
    "LIST_QUERIES",
    "MEMORY_DOOR",
    "QUERY_TIMEOUT_S",
    "READ_CYPHER",
    "SEARCH",
    "STRUCTURED_OUTPUT",
    "WHATIF_PREVIEW",
    "Decision",
    "Guard",
    "agent_queries",
    "reads_judgments",
    "short_name",
]

READ_CYPHER = "mcp__relate__read_cypher"
GET_SCHEMA = "mcp__relate__get_schema"
LIST_QUERIES = "mcp__barid__list_queries"
ESTIMATE_SAVING = "mcp__barid__estimate_saving"
SEARCH = "mcp__barid__search"
ENHANCED_SCHEMA = "mcp__barid__get_enhanced_schema"
WHATIF_PREVIEW = "mcp__barid__whatif_preview"
STRUCTURED_OUTPUT = "StructuredOutput"
"""The SDK's synthetic tool that carries the final structured answer."""

ALLOWED_TOOLS = (
    READ_CYPHER,
    GET_SCHEMA,
    LIST_QUERIES,
    ESTIMATE_SAVING,
    SEARCH,
    ENHANCED_SCHEMA,
    WHATIF_PREVIEW,
)
BARID_TOOLS = (LIST_QUERIES, ESTIMATE_SAVING, SEARCH, ENHANCED_SCHEMA, WHATIF_PREVIEW)
"""Barid's in-process tools: read-only, and deterministic over the harness's own connection."""
AGENT_PREFIXES = ("agent_", "fdd_", "mv_")
BOUNDS = {"limit": 500, "k": 50}
"""Parameters that bound a result, with their largest accepted value."""
QUERY_TIMEOUT_S = 10
"""Statement budget of every ``read_cypher`` call, in seconds. The guard sends it as the call's
``timeout_seconds``: on Relate 1.4 that argument is what bounds an MCP stdio call, since the
server's ``--query-timeout-secs`` and ``--query-timeout-max-secs`` do not reach it."""

JUDGMENT_NAMES = (Label.JUDGMENT, Label.QUERY_RUN, Rel.ABOUT, Rel.EVIDENCED_BY, Rel.RECOMMENDS)
"""The agent's own part of the ledger. Interventions and Outcomes are M&V's, and readable."""
_JUDGMENTS = re.compile(r"[:|]\s*`?(" + "|".join(sorted(JUDGMENT_NAMES)) + r")`?\b")


MEMORY_DOOR = ("agent_feedback_in_force", "agent_memory_trail")
"""The two memory reads the agent may run although they name ABOUT (see the module docstring)."""


def reads_judgments(statement: str) -> bool:
    """True when the statement names a Judgment or QueryRun label or their relationship types."""
    return bool(_JUDGMENTS.search(statement))


def agent_queries(catalog: Catalog) -> dict[str, Query]:
    """The catalogue entries the diagnosing agent may run, by id."""
    return {
        q.id: q
        for q in catalog
        if q.kind == "catalog"
        and q.id.startswith(AGENT_PREFIXES)
        and q.meta.get("audience") != "harness"
        and (q.id in MEMORY_DOOR or not reads_judgments(q.statement))
    }


def short_name(tool: str) -> str:
    """``mcp__relate__read_cypher`` -> ``read_cypher``."""
    return tool.rsplit("__", 1)[-1]


@dataclass(frozen=True, slots=True)
class Decision:
    """The guard's verdict on one tool call."""

    tool: str
    allow: bool
    reason: str
    query_id: str | None = None
    params: dict[str, Any] | None = None
    updated_input: dict[str, Any] | None = None
    explore: bool = False
    fingerprint: str | None = None


@dataclass(slots=True)
class Guard:
    """Decides tool calls against the catalogue. Pure: no I/O, so it is tested directly."""

    catalog: Catalog
    explore: bool = False
    queries: dict[str, Query] = field(init=False)

    def __post_init__(self) -> None:
        self.queries = agent_queries(self.catalog)

    def decide(self, tool: str, tool_input: dict[str, Any]) -> Decision:
        if tool in (GET_SCHEMA, STRUCTURED_OUTPUT, *BARID_TOOLS):
            return Decision(tool, allow=True, reason="read-only tool")
        if tool != READ_CYPHER:
            return Decision(tool, allow=False, reason=f"{tool} is not available; only {_tool_list()} are.")
        return self._read_cypher(tool_input)

    def _read_cypher(self, tool_input: dict[str, Any]) -> Decision:
        statement = str(tool_input.get("statement") or "").strip()
        params: Any = tool_input.get("parameters") or {}
        if not isinstance(params, dict):
            return Decision(READ_CYPHER, allow=False, reason="parameters must be a JSON object.")
        params = dict[str, Any](params)
        by_id = self.queries.get(statement)
        query = by_id or self.catalog.match_statement(statement) or self._any_entry(statement)
        if query is not None and query.id not in self.queries:
            return Decision(
                READ_CYPHER,
                allow=False,
                reason=f"Catalogue entry {query.id!r} is for Barid's own code. {self._hint(statement)}",
            )
        if query is None:
            if self.explore:
                return Decision(
                    READ_CYPHER,
                    allow=True,
                    reason="explore mode: free read-only statement",
                    updated_input=_budgeted(statement, params),
                    explore=True,
                )
            return Decision(
                READ_CYPHER,
                allow=False,
                reason=f"read_cypher only runs catalogue queries. {self._hint(statement)}",
            )
        params = sanitise_fulltext(query, params)
        problems = check_params(query, params)
        if problems:
            return Decision(
                READ_CYPHER,
                allow=False,
                reason=f"{query.id}: {'; '.join(problems)}. Declared parameters: {_describe(query)}.",
                query_id=query.id,
            )
        return Decision(
            READ_CYPHER,
            allow=True,
            reason=f"catalogue entry {query.id}",
            query_id=query.id,
            params=params,
            updated_input=_budgeted(query.statement, params),
            fingerprint=query.fingerprint,
        )

    def _any_entry(self, query_id: str) -> Query | None:
        return next((q for q in self.catalog if q.id == query_id), None)

    def _hint(self, statement: str) -> str:
        close = self.close_ids(statement)
        named = ", ".join(f"{q} ({self.queries[q].title})" for q in close)
        return (
            "Pass a catalogue id as `statement` (for example "
            f"{close[0]!r}) with exactly its declared parameters. Closest entries: {named}. "
            "Call list_queries for the full catalogue."
        )

    def close_ids(self, statement: str, n: int = 3) -> list[str]:
        """Catalogue ids nearest to what the model tried: by id spelling, else by statement text."""
        ids = sorted(self.queries)
        by_name = difflib.get_close_matches(statement, ids, n=n, cutoff=0.5)
        if by_name:
            return by_name
        text = normalise(statement).lower()
        scored = sorted(
            ids,
            key=lambda i: (
                -difflib.SequenceMatcher(None, text, normalise(self.queries[i].statement).lower()).ratio()
            ),
        )
        return scored[:n]


def check_params(query: Query, params: dict[str, Any]) -> list[str]:
    """Problems with ``params`` for ``query``: missing, unexpected, mistyped or out-of-bounds values.

    A parameter declared with a type (front matter v2) is checked against it here, so a wrong
    value is refused before anything reaches Relate, with the declaration in the message.
    """
    problems: list[str] = []
    missing = sorted(set(query.params) - set(params))
    extra = sorted(set(params) - set(query.params))
    if missing:
        problems.append(f"missing parameters {missing} (pass null where the description allows it)")
    if extra:
        problems.append(f"unexpected parameters {extra}")
    problems += [
        problem
        for name, spec in query.types.items()
        if name in params and (problem := type_problem(spec, params[name]))
    ]
    for name, largest in BOUNDS.items():
        if name not in query.params or name not in params or name in query.types:
            continue
        value = params[name]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= largest:
            problems.append(f"{name} must be an integer from 1 to {largest}")
    return problems


_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def type_problem(spec: Param, value: Any) -> str | None:
    """Why ``value`` does not fit ``spec``, in words the model can act on; None when it fits."""
    if value is None:
        return None if spec.nullable else f"{spec.name} must not be null: pass {spec.summary()}"
    items: list[Any] = cast("list[Any]", value) if isinstance(value, list) else []
    fits = (
        _scalar_fits(spec, value)
        if spec.type in _SCALARS
        else isinstance(value, list) and all(_scalar_fits(spec, item) for item in items)
    )
    if fits:
        return None
    return f"{spec.name} must be {spec.summary()}; got {json.dumps(value, default=str)[:80]}"


_SCALARS = frozenset({"string", "date", "int", "number"})


def _scalar_fits(spec: Param, value: Any) -> bool:
    """One value against the declared type; a list type checks each item against its item type."""
    base = spec.type.removesuffix("s") if spec.type in ("strings", "numbers") else spec.type
    if base in ("string", "date"):
        return (
            isinstance(value, str)
            and (base == "string" or _is_day(value))
            and (not spec.values or value in spec.values)
            and (spec.pattern is None or re.search(spec.pattern, value) is not None)
        )
    numeric = not isinstance(value, bool) and isinstance(value, int | float) and math.isfinite(value)
    return (
        numeric
        and (base == "number" or isinstance(value, int))
        and (spec.range is None or spec.range[0] <= value <= spec.range[1])
    )


def _is_day(value: str) -> bool:
    if not _DAY.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


_FULLTEXT = re.compile(r"FULLTEXT\s+INDEX\s+\w+\s+FOR\s+\$(\w+)", re.IGNORECASE)
_UNSAFE_TERMS = re.compile(r"[\"'()\\]|\^(?![0-9])")
"""What Relate 1.4's full-text parser rejects in typed text: quotes and parentheses (no phrase search,
no grouping from a person's input), backslashes, and a ``^`` that is not a boost."""


def sanitise_fulltext(query: Query, params: dict[str, Any]) -> dict[str, Any]:
    """``params`` with each full-text search string cleaned of what Relate 1.4 cannot parse."""
    fields = set(_FULLTEXT.findall(query.statement))
    return {
        name: " ".join(_UNSAFE_TERMS.sub(" ", value).split())
        if name in fields and isinstance(value, str)
        else value
        for name, value in params.items()
    }


def _budgeted(statement: str, params: dict[str, Any]) -> dict[str, Any]:
    """The ``read_cypher`` input the server runs: only these keys, so the model cannot set its own budget."""
    return {"statement": statement, "parameters": params, "timeout_seconds": QUERY_TIMEOUT_S}


def _describe(query: Query) -> str:
    return (
        "; ".join(
            f"{name}: {text.rstrip('.')}"
            + (f" ({query.types[name].summary()})" if name in query.types else "")
            for name, text in query.params.items()
        )
        or "none"
    )


def _tool_list() -> str:
    return ", ".join(short_name(t) for t in ALLOWED_TOOLS)
