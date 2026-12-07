"""Explore: the free read-only Cypher the agent may write when no catalogue query answers.

Ask (the catalogue) comes first; Explore is the text-to-Cypher fallback, on only with
``--explore``. A free statement passes three guards before it runs, and its result is never
mistaken for an answer:

1. **Relate** (:func:`explain`): ``EXPLAIN`` on a read-only connection of Explore's own
   (:func:`planner`), never the harness's, which may be the store's writer. ``EXPLAIN`` plans and
   never runs, and a write that slipped past it would still be refused by the connection. The
   statement must plan as a pure read (query type ``r``; Relate 1.4 says ``rw`` for a write
   hidden in ``CALL {}``, ``FOREACH`` or ``LOAD CSV``, ``w`` for ``CREATE`` and ``s`` for a
   schema change), name only labels, relationship types, properties and parameters the store
   has (warnings 01N50, 01N51, 01N52, 01N60), and join its patterns (03N90, a cartesian
   product). A refusal carries Relate's own message.
2. **Text** (:func:`refusal`, checked first because it is cheaper): no ``LOAD CSV``, no
   variable-length path without an upper bound, no procedure or namespaced function outside a
   read-only allow-list (the risk Neo4j's own MCP page names: a custom procedure misclassified
   as read-only), and not the agent's own judgments.
3. **The server**: the read-only MCP server runs it ``--safe`` within the statement budget.

**The repair loop is bounded.** A refused statement may be repaired once: the next statement
is the repair. If the repair is refused too, Explore closes for the rest of the session and
every later free statement is refused with the reason, so a model cannot loosen a statement
step by step until something runs. A statement that passes resets the count. Every statement
that ran is kept (:attr:`Explorer.statements`) and echoed with its result, so the final one is
always shown.

**Nothing is not none.** A statement that runs and returns zero rows comes back as "Returned
nothing: possibly a wrong label or direction", with the statement and parameters asked, and
never as an answer. On 1.4 a relationship written in the wrong direction raises no warning at
all (``EXPLAIN`` on the campus store: zero rows, no notification), which is why zero rows alone
is enough. Rows that do come back are marked as Explore output: evidence for the conversation,
not a finding; an unknown-name warning on the run is passed on with them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import relate

from barid.agent.guard import Decision, reads_judgments
from barid.agent.session import content_text, fit_rows
from barid.catalog import statement_params

__all__ = [
    "CARTESIAN_PRODUCT",
    "MAX_HOPS",
    "NOTHING",
    "PROCEDURES",
    "REPAIRS",
    "UNKNOWN_NAMES",
    "Explorer",
    "Plan",
    "explain",
    "refusal",
    "result_text",
]

REPAIRS = 1
"""Repairs allowed after a refused statement; one more refusal closes Explore for the session."""
UNKNOWN_NAMES = frozenset({"01N50", "01N51", "01N52"})
"""Relate 1.4's warnings for an unknown label, relationship type and property key."""
MISSING_PARAMETER = "01N60"
CARTESIAN_PRODUCT = "03N90"
"""Relate 1.4's performance notice for MATCH patterns that share no node: every row of one times
every row of the other. Explore refuses it and passes on Relate's remedy."""
NOTHING = "Returned nothing: possibly a wrong label or direction."

PROCEDURES = frozenset(
    {
        "db.labels",
        "db.relationshiptypes",
        "db.propertykeys",
        "db.schema.visualization",
        "db.schema.nodetypeproperties",
        "db.schema.reltypeproperties",
        "db.index.fulltext.querynodes",
        "db.index.vector.querynodes",
    }
)
"""Procedures Explore may call: Relate's read-only schema and index procedures, by lowercased name."""
FUNCTION_NAMESPACES = frozenset(
    {"date", "datetime", "localdatetime", "localtime", "time", "duration", "vector"}
)
"""Namespaces of the built-in functions Explore may call (``duration.inDays``,
``vector.similarity.cosine``)."""

_LITERAL = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`")
_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_LOAD_CSV = re.compile(r"\bLOAD\s+CSV\b", re.IGNORECASE)
_CALL = re.compile(r"\bCALL\s+([A-Za-z_][\w.]*)", re.IGNORECASE)
_DOTTED_CALL = re.compile(r"(?<![\w.$])([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+)\s*\(")
_UNBOUNDED = re.compile(r"\*\s*(?:\d*\s*\.\.)?\s*[\]{]|\)\s*\{\s*\d*\s*,\s*\}|\)\s*[+*]\s*(?=[(<-])")
"""A variable-length relationship or quantified path with no upper bound: ``[*]``, ``[:T*2..]``,
``(...){1,}``, ``(...)+`` or ``(...)*``."""
MAX_HOPS = 6
"""The longest walk the supply graph needs: storage, plant, ETS, AHU, VAV, zone, room."""


def _code(statement: str) -> str:
    """The statement with literals, quoted names and comments blanked, so words inside them do not count."""
    return _COMMENT.sub(" ", _LITERAL.sub("''", statement))


def refusal(statement: str) -> str | None:
    """Why the text of ``statement`` may not run in Explore (guard 2), or None."""
    code = _code(statement)
    if not code.strip():
        return "the statement is empty."
    if _LOAD_CSV.search(code):
        return "LOAD CSV reads files; Explore reads the graph only."
    if _UNBOUNDED.search(code):
        return (
            f"a variable-length path has no upper bound; give it one (*1..{MAX_HOPS} or {{1,{MAX_HOPS}}}: "
            "the supply graph is never deeper)."
        )
    if reads_judgments(statement):
        return "Explore reads the twin, not the agent's own judgments (Judgment, QueryRun and their links)."
    return _callable_refusal(code)


def _callable_refusal(code: str) -> str | None:
    """Why a procedure or function ``code`` calls is not allowed, or None."""
    for name in _CALL.findall(code):
        if name.lower() not in PROCEDURES:
            return (
                f"procedure {name} is not on the read-only allow-list ({', '.join(sorted(PROCEDURES))}); "
                "use a MATCH or a SEARCH clause instead."
            )
    for name in _DOTTED_CALL.findall(code):
        namespace = name.lower().split(".", 1)[0]
        if name.lower() not in PROCEDURES and namespace not in FUNCTION_NAMESPACES:
            return f"function {name} is not a built-in function Explore may call."
    return None


@dataclass(frozen=True, slots=True)
class Plan:
    """What ``EXPLAIN`` on Relate says about a statement, without running it."""

    query_type: str | None
    warnings: tuple[tuple[str, str], ...] = ()
    """``(gql_status, description)`` of each notification Barid acts on."""
    error: str | None = None

    @property
    def problem(self) -> str | None:
        """Why the statement may not run (guard 1), in Relate's words; None when it is a plain read."""
        if self.error is not None:
            return f"Relate could not plan it: {self.error}"
        if self.query_type != "r":
            kind = {"w": "a write", "rw": "a read and a write", "s": "a schema change"}.get(
                str(self.query_type)
            )
            what = kind or "not a pure read"
            return f"Relate plans it as query type {self.query_type!r} ({what}); Explore runs reads only."
        named = [f"{code} {text.rstrip('.')}" for code, text in self.warnings]
        return f"Relate warns: {'; '.join(named)}." if named else None


def planner(store: Path) -> relate.Connection:
    """The read-only connection to ``store`` Explore plans on; the caller closes it."""
    return relate.connect(str(store), read_only=True)


def explain(db: relate.Connection, statement: str, params: dict[str, Any]) -> Plan:
    """Plan ``statement`` with ``EXPLAIN`` on ``db``; it is never run. Missing parameters are reported."""
    try:
        summary = db.execute("EXPLAIN " + statement, params).consume()
    except relate.Error as exc:
        return Plan(query_type=None, error=" ".join(str(exc).split())[:500])
    acted = UNKNOWN_NAMES | {MISSING_PARAMETER, CARTESIAN_PRODUCT}
    warnings = tuple(
        (str(n.get("gql_status")), _notice(n)) for n in summary.notifications if n.get("gql_status") in acted
    )
    return Plan(query_type=summary.query_type, warnings=warnings)


def _notice(notification: dict[str, Any]) -> str:
    text = str(notification.get("description") or notification.get("title") or "").rstrip(".")
    remedy = notification.get("remedy")
    if notification.get("gql_status") == CARTESIAN_PRODUCT and remedy:
        return f"{text}. {str(remedy).rstrip('.')}"
    return text


@dataclass(slots=True)
class Explorer:
    """Vets one session's free statements and keeps its repair count.

    ``db`` is a read-only connection (:func:`planner`), only used to plan.
    """

    db: relate.Connection
    refused: int = 0
    closed: bool = False
    statements: list[str] = field(default_factory=list[str])
    """Every free statement allowed to run, in order: the final one is what the answer rests on."""

    def vet(self, decision: Decision, tool_input: dict[str, Any]) -> Decision:
        """The guard's ``decision`` for a free statement, refused here when a guard of Explore says no."""
        if not decision.explore:
            return decision
        statement = str(tool_input.get("statement") or "").strip()
        raw: Any = tool_input.get("parameters") or {}
        params = cast("dict[str, Any]", raw) if isinstance(raw, dict) else {}
        if self.closed:
            return self._refuse(
                decision, "Explore is closed for this session: a statement and its repair were both refused."
            )
        problem = refusal(statement) or explain(self.db, statement, params).problem
        if problem is None:
            self.refused = 0
            self.statements.append(statement)
            return decision
        self.refused += 1
        if self.refused > REPAIRS:
            self.closed = True
            return self._refuse(
                decision,
                f"{problem} That was the repair; Explore is now closed for this session. Answer from "
                "catalogue queries, or say that Explore could not answer the question.",
            )
        return self._refuse(decision, f"{problem} You may repair it once: send one corrected statement.")

    @staticmethod
    def _refuse(decision: Decision, reason: str) -> Decision:
        return replace(
            decision, allow=False, reason=f"Explore refused the statement. {reason}", updated_input=None
        )


def result_text(statement: str, params: dict[str, Any], content: Any) -> str:
    """What the model is told of an Explore result (MCP content): rows marked Explore, or returned nothing."""
    text = content_text(content)
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError:
        data = {"error": text}
    payload = cast("dict[str, Any]", data) if isinstance(data, dict) else {}
    rows: list[Any] = list(payload.get("rows") or [])
    notes: list[Any] = list(payload.get("notifications") or [])
    warned = sorted({str(n.get("gql_status")) for n in notes if isinstance(n, dict)} & UNKNOWN_NAMES)
    asked = {
        "statement": statement,
        "parameters": {k: params.get(k) for k in sorted(statement_params(statement))},
    }
    if payload.get("error"):
        return json.dumps({"explore": "Relate refused the statement.", "error": payload["error"], **asked})
    why = f" Relate warned {', '.join(warned)} (a name the store does not have)." if warned else ""
    if not rows:
        return json.dumps(
            {
                "explore": f"{NOTHING}{why} This is not an answer: do not report it as 'none found'. "
                "Check the "
                "labels, relationship types and their direction in get_schema, or say the question is open.",
                "row_count": 0,
                **asked,
            },
            ensure_ascii=False,
        )
    answer: dict[str, Any] = {
        "explore": "Explore rows: evidence for the conversation, not a finding. Cite catalogue queries "
        f"for findings.{why}",
        "row_count": len(rows),
        "columns": [str(c) for c in payload.get("columns") or []],
        **asked,
    }
    shown, note = fit_rows(rows, beside=len(json.dumps(answer, ensure_ascii=False, default=str)) + 10)
    answer["rows"] = shown
    if note is not None:
        answer["rows_left_out"] = note
    return json.dumps(answer, ensure_ascii=False, default=str)
