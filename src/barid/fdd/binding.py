"""Run each rule's Cypher binding query and turn its rows into role-to-stream bindings.

The binding query is where portability lives: it finds, from Brick topology alone, which
stream plays each role on each piece of equipment. Python checks the contract the other
way round, so a query and its rule cannot drift apart silently.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import relate

from barid.catalog import Catalog, Query
from barid.fdd.rules import RuleSpec
from barid.schema import Label

__all__ = ["QUERIES", "Binding", "BindingError", "bind", "rule_phrases", "rule_queries", "stream_units"]

QUERIES = Path(__file__).resolve().parents[3] / "queries"
"""The repository's query catalogue; rule binding queries live in its ``rules/`` folder."""


class BindingError(RuntimeError):
    """A binding query broke its contract with the rule it binds."""


@dataclass(frozen=True, slots=True)
class Binding:
    """One rule bound to one piece of equipment."""

    rule: RuleSpec
    equipment_id: str
    roles: Mapping[str, str]
    """Role name to stream id, for every role the graph could bind."""
    params: Mapping[str, object] = field(default_factory=dict[str, object])


def rule_queries(root: Path = QUERIES) -> dict[str, Query]:
    """Binding queries keyed by rule id (the ``rules`` kind of the catalogue)."""
    return {query.id: query for query in Catalog.load(root).of_kind("rules")}


def rule_phrases(root: Path = QUERIES) -> dict[str, str]:
    """Each rule's short phrase from its file's front matter: what a facility manager would say
    after the place's name ("cooled while empty"), the words a card's title is made of."""
    return {rule: str(q.meta["phrase"]) for rule, q in rule_queries(root).items() if q.meta.get("phrase")}


def _as_mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        return {}
    return {str(k): v for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]


_STREAM_UNITS = (
    f"MATCH (p:`{Label.POINT}`) WHERE p.stream_id IN $streams "
    "RETURN p.stream_id AS stream, p.unit AS unit LIMIT 100000"
)


def stream_units(db: relate.Connection, streams: Sequence[str]) -> dict[str, str]:
    """The unit the graph records for each stream (streams without one are left out)."""
    rows = db.execute(_STREAM_UNITS, {"streams": sorted(set(streams))}).fetchall()
    return {str(r["stream"]): str(r["unit"]) for r in rows if r["unit"] is not None}


def bind(
    db: relate.Connection,
    rules: Sequence[RuleSpec],
    queries: Mapping[str, Query],
    *,
    equipment: Sequence[str] | None = None,
) -> list[Binding]:
    """Bind every rule to every piece of equipment whose graph supplies its required roles."""
    bindings: list[Binding] = []
    restrict = list(equipment) if equipment else None
    for rule in rules:
        query = queries.get(rule.id)
        if query is None:
            msg = f"rule {rule.id!r} has no binding query in queries/rules/"
            raise BindingError(msg)
        for row in db.execute(query.statement, {"equipment": restrict}).fetchall():
            raw = _as_mapping(row["roles"])
            unexpected = sorted(set(raw) - set(rule.roles))
            if unexpected:
                msg = f"{rule.id}: binding returned undeclared roles {unexpected}"
                raise BindingError(msg)
            roles = {role: str(stream) for role, stream in raw.items() if stream is not None}
            missing = [role for role in rule.required if role not in roles]
            if missing:
                msg = f"{rule.id}: binding for {row['equipment']} lacks required roles {missing}"
                raise BindingError(msg)
            params = {k: v for k, v in _as_mapping(row["params"]).items() if v is not None}
            bindings.append(Binding(rule, str(row["equipment"]), roles, params))
    return bindings
