"""Barid graph schema: vocabulary, constraints, indexes and the enforced graph type."""

from __future__ import annotations

from importlib import resources
from typing import TYPE_CHECKING

from barid.schema.labels import (
    NOT_ADDRESSABLE,
    PRIMARY_LABELS,
    UMBRELLA_LABELS,
    primary_label,
    stamp_labels,
)
from barid.schema.vocabulary import BRICK_CLASS, DAY_PROFILE_DIM, SEARCH_DIM, Label, Rel

if TYPE_CHECKING:
    from relate import Connection

__all__ = [
    "BRICK_CLASS",
    "DAY_PROFILE_DIM",
    "NOT_ADDRESSABLE",
    "PRIMARY_LABELS",
    "SCHEMA_VERSION",
    "SEARCH_DIM",
    "UMBRELLA_LABELS",
    "Label",
    "Rel",
    "apply_schema",
    "primary_label",
    "split_statements",
    "stamp_labels",
]

SCHEMA_VERSION = "2.1.0"
"""Bumped on any breaking change to labels, relationship types or required properties."""

# Order matters: the graph type (which owns every key) first, then indexes.
_SCHEMA_FILES = ("graph_type.cypher", "schema.cypher")


def split_statements(text: str) -> list[str]:
    """Split a Cypher script into statements, dropping ``//`` comment lines.

    Statements are separated by ``;``. Semicolons inside string literals are not
    supported, which is fine for schema scripts and kept deliberately simple.
    """
    lines = (line for line in text.splitlines() if not line.lstrip().startswith("//"))
    return [stmt.strip() for stmt in "\n".join(lines).split(";") if stmt.strip()]


def apply_schema(db: Connection) -> int:
    """Apply constraints, indexes and the graph type to ``db``. Idempotent.

    Returns the number of statements executed.
    """
    executed = 0
    package = resources.files(__package__)
    for name in _SCHEMA_FILES:
        for statement in split_statements(package.joinpath(name).read_text(encoding="utf-8")):
            db.execute(statement).consume()
            executed += 1
    return executed
