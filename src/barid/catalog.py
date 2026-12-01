"""The query catalogue: versioned, documented, parameterised Cypher.

Every query Barid runs (agent tools, FDD rules, CI invariants) lives in ``queries/`` as
a ``.cypher`` file with a YAML header written in ``//`` comments::

    // ---
    // id: blast_radius
    // title: Upstream equipment ranked by symptomatic zones
    // description: Which AHU explains the most zones that are too cold?
    // params:
    //   building: Building id
    // ---
    MATCH ...

One file therefore serves three readers: the agent (which may only run catalogue
statements), CI (which runs the checks) and the documentation (which renders headers).

A parameter is declared either by its description alone (the first format) or, for every entry
the agent can call, with its type and the values it accepts::

    // params:
    //   status:
    //     type: string?
    //     values: [open, resolved]
    //     description: open, resolved, or null for both.
    //   limit:
    //     type: int
    //     range: [1, 500]
    //     description: Maximum number of faults to return.

``type`` is one of :data:`PARAM_TYPES`, the kinds the browser's catalogue uses, with a trailing
``?`` when the parameter also accepts null. ``values`` (allowed values), ``range`` (inclusive
bounds), ``pattern`` (a regular expression a string must match), ``unit`` and ``example`` are
optional. The description stays what :attr:`Query.params` holds, so both formats read the same.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import yaml

__all__ = ["PARAM_TYPES", "Catalog", "CatalogError", "Param", "Query", "normalise", "statement_params"]

_HEADER = re.compile(r"\A(?://[^\n]*\n)*?//\s*---\s*\n(?P<body>(?://[^\n]*\n)*?)//\s*---\s*\n", re.MULTILINE)
_WS = re.compile(r"\s+")
_LITERAL = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`|//[^\n]*")
_PARAM = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")

PARAM_TYPES = ("string", "date", "int", "number", "strings", "numbers")
"""Parameter kinds: a string, a local date ``YYYY-MM-DD``, an integer, a number, and lists of strings
or numbers."""
_SPEC_KEYS = frozenset({"type", "description", "values", "range", "pattern", "unit", "example"})


class CatalogError(ValueError):
    """A catalogue file is malformed or a lookup failed."""


def normalise(statement: str) -> str:
    """Collapse whitespace and strip a trailing ``;`` so statements compare reliably."""
    return _WS.sub(" ", statement).strip().rstrip(";").strip()


def statement_params(statement: str) -> set[str]:
    """The ``$name`` parameters a statement reads, outside string literals, quoted names and comments."""
    return set(_PARAM.findall(_LITERAL.sub(" ", statement)))


@dataclass(frozen=True, slots=True)
class Param:
    """One declared parameter: its type and the values it accepts."""

    name: str
    type: str
    nullable: bool
    description: str
    values: tuple[str, ...] = ()
    range: tuple[float, float] | None = None
    pattern: str | None = None
    unit: str | None = None
    example: Any = None

    @property
    def kind(self) -> str:
        """The type as the browser's catalogue writes it: ``string``, or ``string?`` when null is accepted."""
        return f"{self.type}?" if self.nullable else self.type

    def summary(self) -> str:
        """What the parameter accepts, as a phrase: ``an integer from 1 to 500``, ``one of 'open', 'resolved',
        or null``."""
        if self.values:
            text = "a list of " if self.type == "strings" else ""
            text += "one of " + ", ".join(map(repr, self.values))
        else:
            text = _NOUNS[self.type]
        if self.range is not None:
            low, high = (int(b) if float(b).is_integer() else b for b in self.range)
            text += f" from {low} to {high}"
        if self.pattern:
            text += f" matching {self.pattern}"
        if self.unit:
            text += f", in {self.unit}"
        if self.nullable:
            text += ", or null"
        if self.example is not None:
            text += f" (e.g. {self.example!r})"
        return text


_NOUNS = {
    "string": "a string",
    "date": "a local date YYYY-MM-DD",
    "int": "an integer",
    "number": "a number",
    "strings": "a list of strings",
    "numbers": "a list of numbers",
}


def _param(path: Path, name: str, spec: Any) -> Param | None:
    """A typed declaration, None for a description-only one, or a CatalogError naming the file."""
    if not isinstance(spec, dict):
        return None
    spec = cast("dict[str, Any]", spec)
    kind = str(spec.get("type", ""))
    base = kind.removesuffix("?")
    bounds = spec.get("range")
    problems = [
        f"has unknown keys {sorted(set(spec) - _SPEC_KEYS)}" if set(spec) - _SPEC_KEYS else "",
        "" if base in PARAM_TYPES else f"has type {kind!r}, not one of {', '.join(PARAM_TYPES)} (? for null)",
        "" if spec.get("description") else "has no description",
        ""
        if bounds is None
        or (isinstance(bounds, list) and len(cast("list[Any]", bounds)) == 2 and base in ("int", "number"))
        else "has a range that is not [low, high] on an int or number",
    ]
    if any(problems):
        msg = f"{path}: parameter {name!r} " + "; ".join(p for p in problems if p)
        raise CatalogError(msg)
    values = [str(v) for v in cast("list[Any]", spec.get("values") or [])]
    return Param(
        name=name,
        type=base,
        nullable=kind.endswith("?"),
        description=str(spec["description"]).strip(),
        values=tuple(values),
        range=None if bounds is None else (float(bounds[0]), float(bounds[1])),
        pattern=None if spec.get("pattern") is None else str(spec["pattern"]),
        unit=None if spec.get("unit") is None else str(spec["unit"]),
        example=spec.get("example"),
    )


@dataclass(frozen=True, slots=True)
class Query:
    """One catalogue entry.

    ``params`` maps each parameter to its description, in both header formats; ``types`` holds the
    typed declarations, empty for an entry that declares descriptions only.
    """

    id: str
    title: str
    description: str
    statement: str
    path: Path
    kind: str
    params: dict[str, str] = field(default_factory=dict[str, str])
    meta: dict[str, Any] = field(default_factory=dict[str, Any])
    types: dict[str, Param] = field(default_factory=dict[str, Param])

    @property
    def fingerprint(self) -> str:
        """SHA-256 of the normalised statement; identifies the exact query text."""
        return hashlib.sha256(normalise(self.statement).encode()).hexdigest()

    @property
    def typed(self) -> bool:
        """True when every parameter declares its type."""
        return set(self.types) == set(self.params)


_PARSED: dict[tuple[Path, str], tuple[tuple[int, int, int], Query]] = {}
"""Queries already parsed, by file and the file's (inode, size, mtime): a long-running process
(the live twin) loads the catalogue on every window, and the YAML headers cost seconds."""


def _parsed(path: Path, kind: str) -> Query:
    stat = path.stat()
    signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
    key = (path, kind)
    cached = _PARSED.get(key)
    if cached is not None and cached[0] == signature:
        return cached[1]
    query = _parse(path, kind)
    _PARSED[key] = (signature, query)
    return query


def _parse(path: Path, kind: str) -> Query:
    text = path.read_text(encoding="utf-8")
    match = _HEADER.match(text)
    if not match:
        msg = f"{path}: missing '// ---' YAML header"
        raise CatalogError(msg)
    header_lines = [line.removeprefix("//").removeprefix(" ") for line in match["body"].splitlines()]
    meta = yaml.safe_load("\n".join(header_lines)) or {}
    if not isinstance(meta, dict):
        msg = f"{path}: header must be a mapping"
        raise CatalogError(msg)
    statement = text[match.end() :].strip()
    for key in ("id", "title", "description"):
        if not meta.get(key):
            msg = f"{path}: header is missing '{key}'"
            raise CatalogError(msg)
    if not statement:
        msg = f"{path}: empty statement"
        raise CatalogError(msg)
    declared: dict[Any, Any] = meta.pop("params", None) or {}
    types = {str(k): p for k, v in declared.items() if (p := _param(path, str(k), v)) is not None}
    params = {str(k): types[str(k)].description if str(k) in types else str(v) for k, v in declared.items()}
    return Query(
        id=str(meta.pop("id")),
        title=str(meta.pop("title")),
        description=str(meta.pop("description")).strip(),
        statement=statement,
        path=path,
        kind=kind,
        params=params,
        meta=meta,
        types=types,
    )


class Catalog:
    """All queries under a root directory, keyed by id. Subdirectory name = kind."""

    def __init__(self, queries: list[Query]) -> None:
        self._by_id: dict[str, Query] = {}
        for query in queries:
            if query.id in self._by_id:
                msg = f"duplicate query id {query.id!r}: {query.path} and {self._by_id[query.id].path}"
                raise CatalogError(msg)
            self._by_id[query.id] = query
        self._by_fingerprint = {q.fingerprint: q for q in queries}

    @classmethod
    def load(cls, root: str | Path) -> Catalog:
        base = Path(root)
        return cls([_parsed(p, p.parent.name) for p in sorted(base.rglob("*.cypher"))])

    def __len__(self) -> int:
        return len(self._by_id)

    def __iter__(self) -> Iterator[Query]:
        return iter(self._by_id.values())

    def get(self, query_id: str) -> Query:
        try:
            return self._by_id[query_id]
        except KeyError:
            msg = f"unknown query id {query_id!r}"
            raise CatalogError(msg) from None

    def of_kind(self, kind: str) -> list[Query]:
        return [q for q in self._by_id.values() if q.kind == kind]

    def match_statement(self, statement: str) -> Query | None:
        """Return the catalogue entry whose text equals ``statement`` (whitespace-insensitive)."""
        return self._by_fingerprint.get(hashlib.sha256(normalise(statement).encode()).hexdigest())
