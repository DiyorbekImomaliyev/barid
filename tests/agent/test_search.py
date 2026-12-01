"""Hybrid search: BM25 and a hash-384 vector fused by reciprocal rank, deterministic and offline,
and its recall on a labelled set of manager queries over the campus and the hotel."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate
import yaml

from barid.agent.guard import SEARCH, Guard
from barid.agent.search import (
    DIMENSIONS,
    RRF_CONSTANT,
    TRADE_WORDS,
    Document,
    Index,
    content_words,
    embed,
    fuse,
    terms,
)
from barid.agent.tools import Toolbox
from barid.catalog import Catalog

REPO = Path(__file__).resolve().parents[2]
STORES = {"campus": REPO / "stores" / "qa-doh-campus-2025.rl", "hotel": REPO / "stores" / "qa-doh-hotel.rl"}
LABELLED = Path(__file__).with_name("search_labelled.yaml")
K = 5

DOCS = [
    Document("equipment", "HTL-AHU-BALL", "AHU", "Ballroom air unit", "HTL-AHU-BALL Ballroom air unit"),
    Document("equipment", "HTL-Z1108-FCU", "FCU", "HTL-Z1108-FCU", "HTL-Z1108-FCU"),
    Document("room", "HTL-BALLROOM", "Room", "Grand ballroom", "HTL-BALLROOM Grand ballroom ballroom"),
    Document(
        "rule",
        "ets_low_delta_t",
        "Rule",
        "Low delta-T",
        "ets_low_delta_t Low chilled-water delta-T at the ETS",
    ),
]


def test_terms_split_as_relates_analyzer_does() -> None:
    assert terms("HTL-Z1108-FCU: Low ΔT, (valve) 26.7°C") == [
        "htl",
        "z1108",
        "fcu",
        "low",
        "δt",
        "valve",
        "26",
        "7",
        "c",
    ]
    assert content_words("Is the ETS delta T low, and why?") == "ets delta t low"


def test_the_vector_is_unit_length_and_the_same_every_time() -> None:
    a, b = embed("ballroom air handler"), embed("ballroom air handler")
    assert len(a) == DIMENSIONS
    assert a == b
    assert math.isclose(sum(x * x for x in a), 1.0)
    assert embed("") == [0.0] * DIMENSIONS


def test_fusion_is_relates_reciprocal_rank_with_ties_by_id() -> None:
    fused = fuse([["a", "b"], ["b", "c"]])
    assert fused["b"] == pytest.approx(1 / (RRF_CONSTANT + 2) + 1 / (RRF_CONSTANT + 1))
    assert fused["a"] == pytest.approx(1 / (RRF_CONSTANT + 1))
    index = Index([Document("x", i, "", i, "same words") for i in ("d2", "d1", "d3")])
    assert [h.id for h in index.search("same words")] == ["d1", "d2", "d3"]


def test_a_hit_shows_its_place_in_both_lists_and_kinds_filter() -> None:
    index = Index(DOCS)
    hits = index.search("ballroom air handler", limit=2)
    assert [h.id for h in hits] == ["HTL-AHU-BALL", "HTL-BALLROOM"]
    assert (hits[0].words_rank, hits[0].vector_rank) == (1, 2)
    assert hits[0].rrf == pytest.approx(1 / (RRF_CONSTANT + 1) + 1 / (RRF_CONSTANT + 2), abs=1e-6)
    assert [h.id for h in index.search("ballroom", kinds=["room"])] == ["HTL-BALLROOM"]


def test_the_trade_words_find_a_unit_by_what_people_call_it() -> None:
    row = {
        "kind": "equipment",
        "id": "HTL-Z1108-FCU",
        "label": "FCU",
        "title": "HTL-Z1108-FCU",
        "text": "HTL-Z1108-FCU",
    }
    doc = Document.of(row)
    assert TRADE_WORDS["FCU"] in doc.text and doc.name is not None and "fan coil" in doc.name
    index = Index([doc, *DOCS[2:]])
    assert index.search("fan coil 1108", limit=1)[0].id == "HTL-Z1108-FCU"


@pytest.fixture(scope="module")
def boxes() -> Iterator[dict[str, Toolbox]]:
    missing = [name for name, path in STORES.items() if not path.exists()]
    if missing:
        pytest.skip(f"stores not built: {missing}")
    catalog = Catalog.load(REPO / "queries")
    dbs = {name: relate.connect(str(path), read_only=True) for name, path in STORES.items()}
    yield {name: Toolbox(db=db, guard=Guard(catalog)) for name, db in dbs.items()}
    for db in dbs.values():
        db.close()


def test_the_search_tool_answers_in_json_and_refuses_bad_input(boxes: dict[str, Toolbox]) -> None:
    text, is_error = boxes["hotel"].call(
        SEARCH, {"text": "ballroom air handler", "kinds": ["equipment"], "limit": 3}
    )
    assert not is_error
    hits = json.loads(text)["hits"]
    assert hits[0] == {
        "kind": "equipment",
        "id": "HTL-AHU-BALL",
        "label": "AHU",
        "title": "Ballroom air unit",
        "rrf": round(2 / (RRF_CONSTANT + 1), 6),
        "words_rank": 1,
        "vector_rank": 1,
    }
    assert all(h["kind"] == "equipment" for h in hits)
    text, is_error = boxes["hotel"].call(SEARCH, {"text": "ballroom", "kinds": ["guests"]})
    assert is_error and "guests" in json.loads(text)["error"]


def test_every_kind_is_indexed_on_both_stores(boxes: dict[str, Toolbox]) -> None:
    for box in boxes.values():
        kinds = {d.kind for d in box.index().documents}
        assert kinds == {"card", "equipment", "finding", "room", "rule"}


def _recall(index: Index, text: str, relevant: list[str]) -> dict[str, float]:
    lists = {
        "words": index.words(text)[:K],
        "vector": index.vector(text)[:K],
        "fused": [h.id for h in index.search(text, limit=K)],
    }
    want = min(len(relevant), K)
    return {name: len(set(relevant) & set(found)) / want for name, found in lists.items()}


def recall_at_k(boxes: dict[str, Toolbox]) -> tuple[int, dict[str, float]]:
    """Mean recall@5 of each list over the labelled set, and how many queries it holds."""
    labelled: dict[str, list[dict[str, Any]]] = yaml.safe_load(LABELLED.read_text())
    scores: dict[str, list[float]] = {"words": [], "vector": [], "fused": []}
    for site, items in labelled.items():
        index = boxes[site].index()
        known = {d.id for d in index.documents}
        for item in items:
            assert set(item["relevant"]) <= known, item["text"]
            for name, value in _recall(index, item["text"], item["relevant"]).items():
                scores[name].append(value)
    n = len(scores["fused"])
    return n, {name: round(sum(values) / n, 3) for name, values in scores.items()}


def test_recall_on_the_labelled_manager_queries(boxes: dict[str, Toolbox]) -> None:
    """Measured on 30 queries (14 campus, 16 hotel): words 0.937, vector 0.963, fused 0.950."""
    n, recall = recall_at_k(boxes)
    assert n >= 20
    assert recall["fused"] >= 0.9, recall
    assert recall["words"] >= 0.9 and recall["vector"] >= 0.9, recall


def test_the_same_question_gives_the_same_hits(boxes: dict[str, Toolbox]) -> None:
    box = boxes["campus"]
    first = box.search("classrooms too cold", None, 10)
    again = Toolbox(db=box.db, guard=box.guard)  # reads the corpus again
    assert again.search("classrooms too cold", None, 10) == first
