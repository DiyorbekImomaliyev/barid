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
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

__all__ = ["Catalog", "CatalogError", "Query", "normalise"]

_HEADER = re.compile(r"\A(?://[^\n]*\n)*?//\s*---\s*\n(?P<body>(?://[^\n]*\n)*?)//\s*---\s*\n", re.MULTILINE)
_WS = re.compile(r"\s+")


class CatalogError(ValueError):
    """A catalogue file is malformed or a lookup failed."""


def normalise(statement: str) -> str:
    """Collapse whitespace and strip a trailing ``;`` so statements compare reliably."""
    return _WS.sub(" ", statement).strip().rstrip(";").strip()


@dataclass(frozen=True, slots=True)
class Query:
    """One catalogue entry."""

    id: str
    title: str
    description: str
    statement: str
    path: Path
    kind: str
    params: dict[str, str] = field(default_factory=dict[str, str])
    meta: dict[str, Any] = field(default_factory=dict[str, Any])

    @property
    def fingerprint(self) -> str:
        """SHA-256 of the normalised statement; identifies the exact query text."""
        return hashlib.sha256(normalise(self.statement).encode()).hexdigest()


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
    params = {str(k): str(v) for k, v in (meta.pop("params", None) or {}).items()}
    return Query(
        id=str(meta.pop("id")),
        title=str(meta.pop("title")),
        description=str(meta.pop("description")).strip(),
        statement=statement,
        path=path,
        kind=kind,
        params=params,
        meta=meta,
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
        return cls([_parse(p, p.parent.name) for p in sorted(base.rglob("*.cypher"))])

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
