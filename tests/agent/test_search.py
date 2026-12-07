"""Search: the entries a store build writes, the one statement that searches them (``agent_search``:
full-text and vector search fused by reciprocal rank in Relate), and its recall on a labelled set
of manager queries over the campus and the hotel."""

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
    KINDS,
    TRADE_WORDS,
    Entry,
    content_words,
    embed,
    params,
    read_entries,
    search,
    similarity,
    terms,
    write_entries,
)
from barid.agent.tools import Toolbox
from barid.catalog import Catalog
from barid.schema import stamp_labels
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
CATALOG = Catalog.load(REPO / "queries")
STORES = {"campus": REPO / "stores" / "qa-doh-campus-2025.rl", "hotel": REPO / "stores" / "qa-doh-hotel.rl"}
LABELLED = Path(__file__).with_name("search_labelled.yaml")
K = 5
RRF = 60

_AT = "datetime('2026-09-01T01:00:00[Asia/Qatar]')"
TOWER = f"""
CREATE (b:Building {{id: 'B', name: 'Tower'}}),
       (l11:Floor {{id: 'L11', name: 'Tower, level 11'}}), (l0:Floor {{id: 'L0', name: 'Tower, level 0'}}),
       (z:Zone {{id: 'Z1108'}}), (zb:Zone {{id: 'ZB'}}),
       (room:GuestRoom:Room {{id: 'R1108', number: '1108', name: 'Room 1108'}}),
       (ballroom:Room {{id: 'BALLROOM', name: 'Grand ballroom', use: 'ballroom'}}),
       (ets:ETS {{id: 'ETS-1', name: 'Tower cooling station'}}),
       (fcu:FCU {{id: 'Z1108-FCU', name: 'HTL-Z1108-FCU'}}),
       (ahu:AHU {{id: 'AHU-BALL', name: 'Ballroom air unit'}}), (vav:VAV {{id: 'BALL-VAV'}}),
       (:VAV {{id: 'V-3', name: 'Corridor box'}}), (:VAV {{id: 'V-1', name: 'Corridor box'}}),
       (:VAV {{id: 'V-2', name: 'Corridor box'}}),
       (rule:Rule {{id: 'guest_room_humidity_high', title: 'Guest room too humid'}}),
       (f:Fault:Finding {{id: 'guest_room_humidity_high:Z1108', code: 'GRH', title: 'Guest room too humid',
                         status: 'open', note: 'Relative humidity above 65 % for six hours.'}}),
       (card:InboxItem {{id: 'C-guest_room_humidity_high:Z1108', state: 'new', opened_at: {_AT},
                        text_source: 'fallback', rank: 1, title: 'Room 1108 too humid at night'}}),
       (note:Feedback {{id: 'F-cmd-1', kind: 'note', text: 'Wedding party in the ballroom until Friday',
                       valid_from: {_AT}, recorded_at: {_AT}, by_role: 'operator', scope: 'zone',
                       source_command: 'cmd-1', review_at: date('2026-09-04')}})
CREATE (b)-[:HAS_FLOOR]->(l11), (b)-[:HAS_FLOOR]->(l0), (l11)-[:HAS_ZONE]->(z), (l0)-[:HAS_ZONE]->(zb),
       (z)-[:HAS_ROOM]->(room), (zb)-[:HAS_ROOM]->(ballroom), (ets)-[:SERVES_BUILDING]->(b),
       (ets)-[:CHW_SUPPLIES]->(fcu), (fcu)-[:SERVES]->(z), (ahu)-[:FEEDS]->(vav), (vav)-[:SERVES]->(zb),
       (f)-[:DETECTED_BY]->(rule), (f)-[:ON]->(z), (card)-[:RAISED_FOR]->(f), (note)-[:ABOUT]->(zb)
"""
"""A small hotel: a guest room on level 11 with its fan coil, a ballroom and its air unit, a finding,
its card and rule, and a note."""


# --- What stays outside the engine ----------------------------------------------------------------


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
    assert terms('"AND" OR (NOT) -x^2') == ["and", "or", "not", "x", "2"]
    assert content_words("Is the ETS delta T low, and why?") == "ets delta t low"


def test_the_vector_is_unit_length_to_six_places_and_the_same_every_time() -> None:
    a, b = embed("ballroom air handler"), embed("ballroom air handler")
    assert len(a) == DIMENSIONS
    assert a == b
    assert math.isclose(sum(x * x for x in a), 1.0, abs_tol=1e-5)
    assert all(round(x, 6) == x for x in a)
    assert embed("") == embed("-- !") == [0.0] * DIMENSIONS


def test_similarity_measures_shared_words_and_word_pieces() -> None:
    assert similarity("chilled water", "chilled water") == pytest.approx(1.0)
    assert similarity("chillers", "chiller") > similarity("chillers", "ballroom")
    assert similarity("", "chiller") == 0.0


def test_the_parameters_are_the_words_their_vector_and_the_kinds() -> None:
    p = params("Room 1108: too humid?", ["room", "card"], 5)
    assert p == {
        "text": "room 1108 too humid",
        "vector": embed("Room 1108: too humid?"),
        "kinds": ["card", "room"],
        "limit": 5,
    }
    assert params("x")["kinds"] == sorted(KINDS)


def test_an_entry_carries_the_trades_words_in_its_text_and_name() -> None:
    entry = Entry.of(
        {
            "kind": "equipment",
            "id": "HTL-Z1108-FCU",
            "label": "FCU",
            "title": "HTL-Z1108-FCU",
            "text": "HTL-Z1108-FCU",
        }
    )
    assert entry.id == "S-HTL-Z1108-FCU"
    assert entry.text == f"HTL-Z1108-FCU {TRADE_WORDS['FCU']}"
    assert entry.name == f"HTL-Z1108-FCU HTL-Z1108-FCU {TRADE_WORDS['FCU']}"


# --- The entries and the statement, on a small store ----------------------------------------------


@pytest.fixture
def tower() -> Iterator[relate.Connection]:
    db = open_store(":memory:")
    db.execute(TOWER).consume()
    stamp_labels(db)
    write_entries(db)
    yield db
    db.close()


def test_every_searchable_node_gets_one_entry_and_a_second_write_changes_nothing(
    tower: relate.Connection,
) -> None:
    rows = tower.execute(
        "MATCH (e:SearchEntry)-[:DESCRIBES]->(x) RETURN e.id AS id, e.kind AS kind, x.id AS node ORDER BY id"
    ).fetchall()
    assert {(r["kind"], r["node"]) for r in rows} == {
        ("card", "C-guest_room_humidity_high:Z1108"),
        ("equipment", "AHU-BALL"),
        ("equipment", "BALL-VAV"),
        ("equipment", "ETS-1"),
        ("equipment", "V-1"),
        ("equipment", "V-2"),
        ("equipment", "V-3"),
        ("equipment", "Z1108-FCU"),
        ("finding", "guest_room_humidity_high:Z1108"),
        ("room", "BALLROOM"),
        ("room", "R1108"),
        ("rule", "guest_room_humidity_high"),
    }
    assert all(r["id"] == "S-" + r["node"] for r in rows)
    assert write_entries(tower) == {
        "SearchEntry": 12,
        "search_entries_written": 0,
        "search_entries_removed": 0,
    }


def test_a_changed_node_is_rewritten_and_a_deleted_one_loses_its_entry(tower: relate.Connection) -> None:
    tower.execute("MATCH (r:Room {id: 'BALLROOM'}) SET r.name = 'Pearl ballroom'").consume()
    tower.execute("MATCH (v:VAV {id: 'V-3'}) DETACH DELETE v").consume()
    assert write_entries(tower) == {
        "SearchEntry": 11,
        "search_entries_written": 1,
        "search_entries_removed": 1,
    }
    assert [h["id"] for h in search(tower, CATALOG, "pearl", ["room"])] == ["BALLROOM"]


def test_a_hit_shows_each_lists_rank_and_score_and_where_it_is(tower: relate.Connection) -> None:
    hits = search(tower, CATALOG, "fan coil 1108", None, 3)
    assert hits[0] == {
        "kind": "equipment",
        "id": "Z1108-FCU",
        "label": "FCU",
        "title": "HTL-Z1108-FCU",
        "rrf": round(2 / (RRF + 1), 6),
        "words_rank": 1,
        "vector_rank": 1,
        "words_score": hits[0]["words_score"],
        "vector_score": hits[0]["vector_score"],
        "name_match": None,
        "building": "Tower",
        "floor": "Tower, level 11",
        "served_by": ["ETS-1"],
        "about": None,
    }
    assert hits[0]["words_score"] > 0 and 0.5 < hits[0]["vector_score"] <= 1
    assert [h["rrf"] for h in hits] == sorted((h["rrf"] for h in hits), reverse=True)


def test_a_card_is_placed_where_its_finding_is(tower: relate.Connection) -> None:
    [card] = search(tower, CATALOG, "too humid at night", ["card"])
    assert (card["about"], card["building"], card["floor"], card["served_by"]) == (
        "Z1108",
        "Tower",
        "Tower, level 11",
        ["Z1108-FCU"],
    )


def test_kinds_filter_inside_the_search(tower: relate.Connection) -> None:
    assert {h["kind"] for h in search(tower, CATALOG, "ballroom", ["room"], 10)} == {"room"}
    assert {h["kind"] for h in search(tower, CATALOG, "guest room too humid", ["rule", "finding"], 10)} == {
        "rule",
        "finding",
    }


def test_notes_are_found_by_their_words_as_soon_as_they_are_written(tower: relate.Connection) -> None:
    [note] = [h for h in search(tower, CATALOG, "wedding", None, 10) if h["kind"] == "note"]
    assert (note["id"], note["label"], note["about"], note["vector_rank"]) == (
        "F-cmd-1",
        "Feedback",
        "ZB",
        None,
    )
    assert (note["building"], note["floor"], note["served_by"]) == ("Tower", "Tower, level 0", ["BALL-VAV"])
    assert search(tower, CATALOG, "wedding", ["room"], 10) == []


def test_equal_scores_rank_by_id(tower: relate.Connection) -> None:
    hits = [h for h in search(tower, CATALOG, "corridor box", ["equipment"], 10) if h["id"].startswith("V-")]
    assert sorted((h["words_rank"], h["id"]) for h in hits) == [(1, "V-1"), (2, "V-2"), (3, "V-3")]


def test_a_name_or_tag_that_is_or_starts_with_the_words_ranks_first(tower: relate.Connection) -> None:
    def first(text: str, n: int = 2) -> list[tuple[str, str | None]]:
        return [(h["id"], h["name_match"]) for h in search(tower, CATALOG, text, None, 10)][:n]

    assert first("room 1108", 3) == [
        ("R1108", "exact"),
        ("C-guest_room_humidity_high:Z1108", "name"),
        ("guest_room_humidity_high", None),
    ]
    assert first("ballroom") == [("BALLROOM", "exact"), ("AHU-BALL", "name")]
    assert first("gran", 1) == [("BALLROOM", "name")]
    assert first("Z1108-F", 1) == [("Z1108-FCU", "tag")]


def test_a_number_the_graph_holds_nowhere_finds_nothing(tower: relate.Connection) -> None:
    assert search(tower, CATALOG, "room 1204") == []
    assert search(tower, CATALOG, "1108 room 77") == []
    # The last word may be half typed: it is held when a word starts with it.
    assert search(tower, CATALOG, "room 110", ["room"])[0]["id"] == "R1108"


def test_words_found_nowhere_need_a_close_vector(tower: relate.Connection) -> None:
    vector_only = params("zzzz qqqq") | {"text": ""}
    assert tower.execute(CATALOG.get("agent_search").statement, vector_only).fetchall(), "noise above 0.5"
    assert search(tower, CATALOG, "zzzz qqqq") == []
    [hit, *_] = search(tower, CATALOG, "balroom")
    assert (hit["words_rank"], hit["vector_score"] >= 0.7) == (None, True)


def test_words_with_no_terms_find_nothing_and_fail_nothing(tower: relate.Connection) -> None:
    assert search(tower, CATALOG, "-- !") == []
    assert search(tower, CATALOG, 'AND "OR" (NOT') == search(tower, CATALOG, "and or not")


# --- The committed stores -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def boxes() -> Iterator[dict[str, Toolbox]]:
    missing = [name for name, path in STORES.items() if not path.exists()]
    if missing:
        pytest.skip(f"stores not built: {missing}")
    dbs = {name: relate.connect(str(path), read_only=True) for name, path in STORES.items()}
    yield {name: Toolbox(db=db, guard=Guard(CATALOG)) for name, db in dbs.items()}
    for db in dbs.values():
        db.close()


_HELD = """
MATCH (e:SearchEntry)-[:DESCRIBES]->(x)
RETURN e.id AS id, x.id AS node, e.kind AS kind, e.title AS title, e.text AS text,
       toFloatList(e.embedding) AS embedding
ORDER BY id
"""


def test_the_stores_hold_the_entries_the_writer_writes_today(boxes: dict[str, Toolbox]) -> None:
    for name, box in boxes.items():
        held = box.db.execute(_HELD).fetchall()
        wanted = read_entries(box.db)
        assert [(r["id"], r["node"], r["kind"], r["title"], r["text"]) for r in held] == [
            (e.id, e.node, e.kind, e.title, e.text) for e in wanted
        ], f"{name}: rebuild the store"
        for row, entry in zip(held, wanted, strict=True):
            assert [round(x, 6) for x in row["embedding"]] == embed(entry.name), row["id"]
        kinds = {r["kind"] for r in held}
        assert kinds == {"card", "equipment", "finding", "room", "rule"}, name


def test_the_search_tool_answers_in_json_and_refuses_bad_input(boxes: dict[str, Toolbox]) -> None:
    text, is_error = boxes["hotel"].call(
        SEARCH, {"text": "ballroom air handler", "kinds": ["equipment"], "limit": 3}
    )
    assert not is_error
    hits = json.loads(text)["hits"]
    assert {k: hits[0][k] for k in ("kind", "id", "label", "title", "rrf", "words_rank", "vector_rank")} == {
        "kind": "equipment",
        "id": "HTL-AHU-BALL",
        "label": "AHU",
        "title": "Ballroom air unit",
        "rrf": round(2 / (RRF + 1), 6),
        "words_rank": 1,
        "vector_rank": 1,
    }
    assert hits[0]["building"] == "QA-DOH Hotel tower"
    assert all(h["kind"] == "equipment" for h in hits)
    text, is_error = boxes["hotel"].call(SEARCH, {"text": "ballroom", "kinds": ["guests"]})
    assert is_error and "guests" in json.loads(text)["error"]


def _found(db: relate.Connection, text: str, mode: str) -> list[str]:
    """The first K ids of one list (the statement given only the words, or only the vector), or fused."""
    p = params(text, None, K)
    if mode == "words":
        p["vector"] = [0.0] * DIMENSIONS
    elif mode == "vector":
        p["text"] = ""
    return [str(r["id"]) for r in db.execute(CATALOG.get("agent_search").statement, p).fetchall()]


def _labelled() -> dict[str, list[dict[str, Any]]]:
    return yaml.safe_load(LABELLED.read_text())


def recall_at_k(boxes: dict[str, Toolbox]) -> tuple[int, dict[str, float], float]:
    """Mean recall@5 of each list and of the fusion over the labelled queries something answers, how
    many there are, and the fusion's mean reciprocal rank of the first relevant hit in the first five."""
    scores: dict[str, list[float]] = {"words": [], "vector": [], "fused": []}
    reciprocal: list[float] = []
    for site, items in _labelled().items():
        db = boxes[site].db
        for item in items:
            relevant = set(item["relevant"])
            if not relevant:
                continue
            for mode, recalls in scores.items():
                found = _found(db, item["text"], mode)
                recalls.append(len(relevant & set(found)) / min(len(relevant), K))
                if mode == "fused":
                    first = next((i for i, key in enumerate(found) if key in relevant), None)
                    reciprocal.append(0.0 if first is None else 1 / (first + 1))
    n = len(reciprocal)
    return n, {mode: round(sum(v) / n, 3) for mode, v in scores.items()}, round(sum(reciprocal) / n, 3)


def test_recall_on_the_labelled_manager_queries(boxes: dict[str, Toolbox]) -> None:
    """Measured on 35 queries (17 campus, 18 hotel): words 0.946, vector 0.940, fused 0.969, MRR@5 0.941.
    The 30 written before the search was tuned score as they did before names ranked first: words
    0.937, vector 0.963, fused 0.963, MRR@5 0.932."""
    n, recall, mrr = recall_at_k(boxes)
    assert n >= 30
    assert recall["fused"] >= 0.95 and mrr >= 0.9, (recall, mrr)
    assert recall["words"] >= 0.9 and recall["vector"] >= 0.9, recall


def test_words_nothing_in_the_site_answers_find_nothing(boxes: dict[str, Toolbox]) -> None:
    """Letters that make no word, a room number the site lacks, a kind of room it does not have: no row,
    though the vector list alone would offer the nearest spellings."""
    unanswered = [
        (site, item["text"]) for site, items in _labelled().items() for item in items if not item["relevant"]
    ]
    assert len(unanswered) >= 8
    found = {(site, text): ids for site, text in unanswered if (ids := _found(boxes[site].db, text, "fused"))}
    assert not found
    nearest = _found(boxes["campus"].db, "room 1204", "vector")
    assert nearest, "the vector list alone finds rooms that look like room 1204"


def test_the_same_question_gives_the_same_hits(boxes: dict[str, Toolbox]) -> None:
    box = boxes["campus"]
    first = box.search("classrooms too cold", None, 10)
    assert Toolbox(db=box.db, guard=box.guard).search("classrooms too cold", None, 10) == first
