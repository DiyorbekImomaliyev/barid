"""Hybrid search: the words of a question and its character trigrams, fused by reciprocal rank.

Two ranked lists over the same documents, both deterministic and offline:

* **Words**: BM25 over terms split the way Relate's full-text index splits them (lowercased runs
  of letters and digits; no stemming, no stop words), so a list ranks as the engine's own
  ``SEARCH ... FULLTEXT INDEX`` would over the same text.
* **Vector**: cosine similarity of 384-dimension embeddings made by hashing each lowercased word
  and its character trigrams, the same kind of embedder as the ``hash-384`` one of Relate's
  hybrid-recall recipe. It measures shared words and word pieces, not meaning, so it finds
  ``chiller`` from ``chillers`` and ``Z1108`` from ``1108``, and needs no model download and no key.

Reciprocal rank fusion merges them as Relate defines it (the ``CALL () { ... UNION ALL ... }``
form and the preview ``COMBINE ... USING WRRF``): an entry earns ``1 / (60 + rank)`` from each
list it is in, ranks counted from 1, and equal fused scores order by id.

The stores hold a full-text index on ``Fault(code, note)`` only and no text embeddings, so the
two lists are computed here, over the documents the catalogue query ``agent_search_corpus``
reads from the store. Each document also carries the building trade's words for its label
(:data:`TRADE_WORDS`), so "fan coil" finds an FCU whose own text says only ``FCU``. Its vector
is made of its name (title, id and those words) and BM25 reads all its words, so a card's long
summary helps the words list without blurring the vector.
"""

from __future__ import annotations

import functools
import hashlib
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "DIMENSIONS",
    "RRF_CONSTANT",
    "STOP_WORDS",
    "TRADE_WORDS",
    "Document",
    "Hit",
    "Index",
    "content_words",
    "cosine",
    "embed",
    "fuse",
    "sparse",
    "terms",
]

DIMENSIONS = 384
RRF_CONSTANT = 60
"""Relate's default fusion constant: it keeps one list's first place from outweighing the other list."""
DEPTH = 50
"""How many entries of each list take part in the fusion."""
K1, B = 1.2, 0.75
"""BM25's term-frequency saturation and length normalisation, as Lucene and Neo4j's full-text index use."""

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
"""What people in the building trade call each kind of node, added to its document's text."""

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
the search index keeps them, as Relate's analyzer does."""

_TERM = re.compile(r"[^\W_]+")


def terms(text: str) -> list[str]:
    """Lowercased runs of letters and digits: how Relate's full-text index splits text."""
    return _TERM.findall(text.lower())


def content_words(text: str) -> str:
    """``text`` as its terms without :data:`STOP_WORDS`: what a question and a description share."""
    return " ".join(t for t in terms(text) if t not in STOP_WORDS)


@functools.cache
def _bucket(feature: str) -> tuple[int, float]:
    """The bucket of a feature and its sign, from a keyed-free BLAKE2b hash: the same on every machine."""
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
    """The unit-length hash-384 vector of ``text``, dense."""
    vector = [0.0] * DIMENSIONS
    for index, value in sparse(text).items():
        vector[index] = value
    return vector


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity of two unit vectors, in [-1, 1]."""
    return sum(x * y for x, y in zip(a, b, strict=True))


def fuse(lists: Iterable[Sequence[str]]) -> dict[str, float]:
    """Reciprocal rank fusion: each id earns ``1 / (RRF_CONSTANT + rank)`` from each list, ranks from 1."""
    scores: dict[str, float] = {}
    for ranked in lists:
        for rank, key in enumerate(ranked, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_CONSTANT + rank)
    return scores


@dataclass(frozen=True, slots=True)
class Document:
    """One searchable entry: what it is, its id, a title to show and the text to search.

    ``name``, when given, is what the vector is made of instead of ``text``: a short name keeps
    a long description from diluting it, while BM25 still reads every word of ``text``.
    """

    kind: str
    id: str
    label: str
    title: str
    text: str
    name: str | None = None

    @classmethod
    def of(cls, row: Mapping[str, Any]) -> Document:
        """A row of ``agent_search_corpus``: the trade's words for its label are added to its text, and its
        vector is made of its title, id and those words."""
        label, title, key = str(row["label"] or ""), str(row["title"]), str(row["id"])
        trade = TRADE_WORDS.get(label, "")
        text = f"{row['text']} {trade}".strip()
        return cls(str(row["kind"]), key, label, title, text, name=f"{title} {key} {trade}".strip())


@dataclass(frozen=True, slots=True)
class Hit:
    """One fused result, with its place in each list (None when the list did not return it)."""

    kind: str
    id: str
    label: str
    title: str
    rrf: float
    words_rank: int | None
    vector_rank: int | None


@dataclass(slots=True)
class Index:
    """BM25 postings and hash-384 vectors over a fixed set of documents, built once.

    Both lists are scored through inverted indexes (term to documents, bucket to documents), so a
    query touches only the documents that share something with it.
    """

    documents: list[Document]
    _postings: dict[str, list[tuple[int, int]]] = field(init=False)
    _lengths: list[int] = field(init=False)
    _buckets: dict[int, list[tuple[int, float]]] = field(init=False)

    def __post_init__(self) -> None:
        self.documents = sorted(self.documents, key=lambda d: (d.kind, d.id))
        self._postings, self._lengths, self._buckets = {}, [], {}
        for n, doc in enumerate(self.documents):
            counts = Counter(terms(doc.text))
            self._lengths.append(sum(counts.values()))
            for term, tf in counts.items():
                self._postings.setdefault(term, []).append((n, tf))
            for bucket, value in sparse(doc.text if doc.name is None else doc.name).items():
                self._buckets.setdefault(bucket, []).append((n, value))

    def _ranked(self, scores: dict[int, float], kinds: frozenset[str] | None, depth: int) -> list[str]:
        kept = [
            (score, self.documents[n].id)
            for n, score in scores.items()
            if score > 0 and (kinds is None or self.documents[n].kind in kinds)
        ]
        kept.sort(key=lambda s: (-s[0], s[1]))
        return [key for _, key in kept[:depth]]

    def words(self, text: str, kinds: frozenset[str] | None = None, depth: int = DEPTH) -> list[str]:
        """Document ids by BM25 score for the query's terms, best first; ones with no term are left out."""
        n = len(self.documents)
        mean = (sum(self._lengths) / n) if n else 1.0
        scores: dict[int, float] = {}
        for term in dict.fromkeys(terms(text)):
            postings = self._postings.get(term, [])
            idf = math.log(1 + (n - len(postings) + 0.5) / (len(postings) + 0.5))
            for doc, tf in postings:
                norm = tf + K1 * (1 - B + B * self._lengths[doc] / mean)
                scores[doc] = scores.get(doc, 0.0) + idf * tf * (K1 + 1) / norm
        return self._ranked(scores, kinds, depth)

    def _cosines(self, text: str) -> dict[int, float]:
        scores: dict[int, float] = {}
        for bucket, weight in sparse(text).items():
            for doc, value in self._buckets.get(bucket, []):
                scores[doc] = scores.get(doc, 0.0) + weight * value
        return scores

    def vector(self, text: str, kinds: frozenset[str] | None = None, depth: int = DEPTH) -> list[str]:
        """Document ids by cosine similarity to the hash-384 vector of the query, best first, above zero."""
        return self._ranked(self._cosines(text), kinds, depth)

    def similar(self, text: str) -> list[tuple[str, float]]:
        """Every document's cosine similarity to ``text``, best first (ties by id)."""
        scores = self._cosines(text)
        ranked = [(doc.id, scores.get(n, 0.0)) for n, doc in enumerate(self.documents)]
        return sorted(ranked, key=lambda s: (-s[1], s[0]))

    def search(self, text: str, kinds: Iterable[str] | None = None, limit: int = 10) -> list[Hit]:
        """The best ``limit`` documents for ``text`` by reciprocal rank fusion of the two lists."""
        allowed = None if kinds is None else frozenset(kinds)
        words, vector = self.words(text, allowed), self.vector(text, allowed)
        fused = fuse([words, vector])
        by_id = {d.id: d for d in self.documents}
        best = sorted(fused, key=lambda key: (-fused[key], key))[:limit]
        return [
            Hit(
                kind=by_id[key].kind,
                id=key,
                label=by_id[key].label,
                title=by_id[key].title,
                rrf=round(fused[key], 6),
                words_rank=words.index(key) + 1 if key in words else None,
                vector_rank=vector.index(key) + 1 if key in vector else None,
            )
            for key in best
        ]
