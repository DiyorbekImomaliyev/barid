"""Search: the one step Relate cannot take for it, and the entries it searches.

Relate runs the search. The catalogue query ``agent_search`` reads two ranked lists over the
search entries in one statement, the full-text index over their words (BM25, accents folded) and
the vector index over their embeddings, adds a third over the words of notes, and fuses the lists
by reciprocal rank. Two things stay outside the engine, here and in the browser's port
(``web/src/lib/search.ts``, held equal to this module by ``scripts/search_parity.py``):

* **A text's vector.** Relate 1.4 stores and searches vectors but makes none, so a text becomes
  one here: each lowercased word, and each character trigram of `` word ``, is hashed (BLAKE2b, 8
  bytes) to a signed bucket of 384, and the sum is scaled to unit length: the ``hash-384``
  embedder of Relate's hybrid-recall recipe. It measures shared words and word pieces, not
  meaning, so it finds ``chiller`` from ``chillers`` and ``Z1108`` from ``1108``, needs no model and
  no key, and gives the same vector on every machine.
* **The entries.** :func:`write_entries` reads every searchable node (``search_entries.cypher``)
  and writes the ``SearchEntry`` that DESCRIBES it: its words with the building trade's words for
  its label (:data:`TRADE_WORDS`), so "fan coil" finds an FCU whose own text says only ``FCU``, and
  the vector of its name (title, id and those words), so a card's long summary helps the words
  list without blurring the vector. A store build writes them last; the live twin rewrites the ones
  that changed whenever it writes findings or cards.
"""

from __future__ import annotations

import functools
import hashlib
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib import resources
from typing import Any

import relate

from barid.catalog import Catalog
from barid.schema import SEARCH_DIM, Label, Rel
from barid.store import run, transaction

__all__ = [
    "DIMENSIONS",
    "ENTRY_PREFIX",
    "KINDS",
    "QUERY",
    "STOP_WORDS",
    "TRADE_WORDS",
    "Entry",
    "content_words",
    "embed",
    "params",
    "read_entries",
    "search",
    "similarity",
    "sparse",
    "terms",
    "write_entries",
]

QUERY = "agent_search"
"""The catalogue query that searches, on both sites."""
DIMENSIONS = SEARCH_DIM
VECTOR_DECIMALS = 6
"""A vector's precision: what a bundle carries (``barid.export.wire``), so the store, the bundle
and the browser's copy hold the same FLOAT32 values and score alike."""
KINDS = ("card", "equipment", "finding", "note", "room", "rule")
"""What a hit can be: an entry's kind, or a note."""
ENTRY_PREFIX = "S-"
"""A search entry's id is this and the id of the node it describes."""

TRADE_WORDS = {
    "AHU": "air handling unit air handler AHU",
    "FCU": "fan coil unit FCU",
    "VAV": "variable air volume box VAV terminal",
    "MAU": "makeup air unit fresh air unit MAU",
    "ETS": "energy transfer station ETS district cooling heat exchanger",
    "CoolingPlant": "district cooling plant chiller plant",
    "ThermalStorage": "thermal energy storage tank TES",
    "Collection": "chilled water riser",
    "GuestRoom": "guest room hotel room",
    "Room": "room space",
    "Fault": "finding fault",
    "Rule": "rule check",
    "InboxItem": "card",
}
"""What people in the building trade call each kind of node, added to its entry's words and name."""

STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "if",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "so",
        "some",
        "that",
        "the",
        "their",
        "them",
        "there",
        "these",
        "this",
        "those",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)
"""English function words, left out where a question is compared with prose (:func:`content_words`);
search keeps them, as Relate's analyzer does."""

_TERM = re.compile(r"[^\W_]+")


def terms(text: str) -> list[str]:
    """Lowercased runs of letters and digits: how Relate's full-text index splits text.

    Joined by spaces they are the words a full-text search is given: no quote, bracket or operator
    survives (Relate reads ``AND``, ``OR`` and ``NOT`` as operators only in capitals), so no text a
    person types can make the search fail.
    """
    return _TERM.findall(text.lower())


def content_words(text: str) -> str:
    """``text`` as its terms without :data:`STOP_WORDS`: what a question and a description share."""
    return " ".join(t for t in terms(text) if t not in STOP_WORDS)


@functools.cache
def _bucket(feature: str) -> tuple[int, float]:
    """The bucket of a feature and its sign, from an unkeyed BLAKE2b hash: the same on every machine."""
    value = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest(), "big")
    return value % DIMENSIONS, 1.0 if value >> 63 else -1.0


@functools.cache
def _word_features(word: str) -> tuple[tuple[int, float], ...]:
    padded = f" {word} "
    return tuple(
        _bucket(f) for f in (f"w:{word}", *(f"t:{padded[i : i + 3]}" for i in range(len(padded) - 2)))
    )


def sparse(text: str) -> dict[int, float]:
    """The unit-length hash-384 vector of ``text`` as its non-zero buckets: each word, and each trigram
    of `` word ``, hashed to a signed bucket."""
    vector: dict[int, float] = {}
    for word in terms(text):
        for index, sign in _word_features(word):
            vector[index] = vector.get(index, 0.0) + sign
    norm = math.sqrt(sum(x * x for x in vector.values()))
    return {i: x / norm for i, x in vector.items() if x} if norm else {}


def embed(text: str) -> list[float]:
    """The hash-384 vector of ``text``, dense and to :data:`VECTOR_DECIMALS` places; zero for no words."""
    vector = [0.0] * DIMENSIONS
    for index, value in sparse(text).items():
        vector[index] = round(value, VECTOR_DECIMALS)
    return vector


def similarity(a: str, b: str) -> float:
    """Cosine similarity of the hash-384 vectors of two texts, in [-1, 1]; 0 when either has no words."""
    left, right = sparse(a), sparse(b)
    return sum(value * right.get(index, 0.0) for index, value in left.items())


# --- Searching ------------------------------------------------------------------------------------


def params(text: str, kinds: Iterable[str] | None = None, limit: int = 10) -> dict[str, Any]:
    """The parameters of ``agent_search`` for what a person typed: its words, their vector, the kinds
    of hit wanted (all when None) and how many."""
    return {
        "text": " ".join(terms(text)),
        "vector": embed(text),
        "kinds": sorted(KINDS if kinds is None else set(kinds)),
        "limit": limit,
    }


def search(
    db: relate.Connection,
    catalog: Catalog,
    text: str,
    kinds: Iterable[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """The best ``limit`` hits for ``text``, as ``agent_search`` ranks them in the store."""
    return [dict(row) for row in run(db, catalog.get(QUERY), params(text, kinds, limit))]


# --- The entries ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Entry:
    """The search entry of one node: what it is, a title to show, its words, and the text its vector
    is made of."""

    node: str
    kind: str
    title: str
    text: str
    name: str

    @property
    def id(self) -> str:
        return ENTRY_PREFIX + self.node

    @classmethod
    def of(cls, row: Mapping[str, Any]) -> Entry:
        """A row of ``search_entries.cypher``, with the trade's words for its label."""
        label, title, node = str(row["label"] or ""), str(row["title"] or row["id"]), str(row["id"])
        trade = TRADE_WORDS.get(label, "")
        return cls(
            node=node,
            kind=str(row["kind"]),
            title=title,
            text=f"{row['text']} {trade}".strip(),
            name=f"{title} {node} {trade}".strip(),
        )


_SEARCHABLE = resources.files(__package__).joinpath("search_entries.cypher").read_text(encoding="utf-8")
_WRITTEN = f"""
MATCH (e:{Label.SEARCH_ENTRY})
OPTIONAL MATCH (e)-[:{Rel.DESCRIBES}]->(x)
RETURN e.id AS id, x.id AS node, e.kind AS kind, e.title AS title, e.text AS text
LIMIT $limit
"""
_WRITE = f"""
UNWIND $rows AS row
MATCH (x:{Label.ADDRESSABLE} {{id: row.node}})
MERGE (e:{Label.SEARCH_ENTRY} {{id: row.id}})
SET e.kind = row.kind, e.title = row.title, e.text = row.text,
    e.embedding = vector(row.embedding, {DIMENSIONS}, FLOAT32), e.primary_label = '{Label.SEARCH_ENTRY}'
MERGE (e)-[:{Rel.DESCRIBES}]->(x)
"""
_REMOVE = f"""
MATCH (e:{Label.SEARCH_ENTRY})
WHERE e.id IN $ids
DETACH DELETE e
"""
_LIMIT = 100_000


def read_entries(db: relate.Connection) -> list[Entry]:
    """The entries the store's searchable nodes call for, by id; a node read twice counts once."""
    by_node: dict[str, Entry] = {}
    for row in db.execute(_SEARCHABLE).fetchall():
        entry = Entry.of(row)
        by_node.setdefault(entry.node, entry)
    return sorted(by_node.values(), key=lambda e: e.id)


def write_entries(db: relate.Connection) -> dict[str, int]:
    """Bring the store's search entries up to date with its nodes, in one transaction.

    An entry whose words, title and node are unchanged is left as it is; the others are written in
    id order, and the entries of nodes no longer searchable (or gone) are removed. A first write
    therefore creates every entry in id order, the order a bundle loads them in the browser: when
    more entries score alike than a list keeps, Relate takes them in that order on both sites.
    Idempotent; returns the number of entries, and how many were written and removed.
    """
    wanted = read_entries(db)
    held = {
        str(row["id"]): (row["node"], row["kind"], row["title"], row["text"])
        for row in db.execute(_WRITTEN, {"limit": _LIMIT}).fetchall()
    }
    changed = [e for e in wanted if held.get(e.id) != (e.node, e.kind, e.title, e.text)]
    gone = sorted(set(held) - {e.id for e in wanted})
    rows = [
        {
            "id": e.id,
            "node": e.node,
            "kind": e.kind,
            "title": e.title,
            "text": e.text,
            "embedding": embed(e.name),
        }
        for e in changed
    ]
    with transaction(db):
        if gone:
            db.execute(_REMOVE, {"ids": gone}).consume()
        if rows:
            db.execute(_WRITE, {"rows": rows}).consume()
    return {
        "SearchEntry": len(wanted),
        "search_entries_written": len(rows),
        "search_entries_removed": len(gone),
    }
