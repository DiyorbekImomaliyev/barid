"""The queries read the graph as a graph, in Relate 1.4's own idioms.

Static rules over every catalogue entry, rule and check:

* a quantified path starts from its bound end (a node matched before, or one looked up by its
  key), so the planner walks out from that one node instead of expanding from every node that
  could reach it; and paths use quantified path patterns, not the old ``*1..4`` ranges;
* a node is looked up by id under a label (``Addressable`` where the kind is open), so the key
  index answers it;
* a node's kind is its ``primary_label``, never ``labels(n)[0]``, whose order is not stable;
* two nodes are joined by a relationship where the graph holds one: a property holding another
  node's id is followed only where no relationship exists, each such join listed in ``JOINS``
  with the relationship it lacks; and a finding's rule is its ``DETECTED_BY`` relationship, not
  its ``rule_id`` copy;
* a full-text or vector search is narrowed right after ``SCORE AS``, where 1.4 applies the
  filter before the search's ``LIMIT``, never by a later ``WHERE`` that drops matches the limit
  already counted;
* catalogue entries take their inputs as parameters only, bound every ``COLLECT {}``, and find
  the nodes a list of ids names by unwinding it into key lookups, never by testing every node's
  id against the list.

The rewrites that brought the queries to these rules change how the engine runs them, not what
they return: ``REWRITES`` keeps each earlier form beside the current one, and a test proves both
give the same rows on the committed stores. What each query costs is in the plan table
(``reports/relate/query-plans.md``) and its ceiling in ``tests/perf/db_hit_ceilings.toml``.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.catalog import Catalog, Query

REPO = Path(__file__).resolve().parents[1]
STORES = REPO / "stores"
CAMPUS, HOTEL, LBNL, FEDERATION = "qa-doh-campus", "qa-doh-hotel", "lbnl-ahu", "federation"
KINDS = ("catalog", "rules", "checks")
"""The query folders the rules hold for."""


@pytest.fixture(scope="module")
def catalogue() -> Catalog:
    return Catalog.load(REPO / "queries")


def _queries(catalogue: Catalog) -> list[Query]:
    return sorted((q for kind in KINDS for q in catalogue.of_kind(kind)), key=lambda q: q.id)


# --- Reading a statement ----------------------------------------------------------------------------

_STRING = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
_COMMENT = re.compile(r"//[^\n]*")


def code(statement: str) -> str:
    """The statement with its string literals and comments blanked, offsets kept."""
    blanked = _STRING.sub(lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[-1], statement)
    return _COMMENT.sub(lambda m: " " * len(m.group(0)), blanked)


def _matching(text: str, at: int, pair: str) -> int:
    """Index of the bracket matching the one at ``at``: forward from an opener, back from a closer."""
    opener, closer = pair
    step = 1 if text[at] == opener else -1
    depth = 0
    i = at
    while 0 <= i < len(text):
        depth += (text[i] == opener) - (text[i] == closer)
        if depth == 0:
            return i
        i += step
    raise ValueError(f"unbalanced {pair} at {at}")


def _brace_depths(text: str) -> list[int]:
    """The ``{}`` nesting depth at every offset."""
    depth, depths = 0, []
    for char in text:
        depth -= char == "}"
        depths.append(depth)
        depth += char == "{"
    return depths


# --- Paths start from their bound end ---------------------------------------------------------------

_QUANTIFIER = re.compile(r"\)\s*\{\s*\d*\s*,\s*\d*\s*\}")
_QUANTIFIER_END = re.compile(r"\{\s*\d*\s*,\s*\d*\s*\}$")
_OLD_RANGE = re.compile(r"-\[[^\]]*\*\s*\d*\s*(?:\.\.\s*\d*\s*)?\]-")
_NODE = re.compile(r"\(\s*([A-Za-z_]\w*)?\s*(?::[^\s{)]+)?\s*(\{[^()]*\})?\s*\)")
_KEYED = re.compile(r"\{\s*id\s*:")


def _step_back(text: str, at: int) -> int | None:
    """From the element of a path starting at ``at``, the start of the element before it, if any."""
    j = at - 1
    while j >= 0 and text[j].isspace():
        j -= 1
    if j < 0:
        return None
    if text[j] == ")":  # a node or a quantified group written beside this one
        return _matching(text, j, "()")
    if text[j] == "}" and (quantifier := _QUANTIFIER_END.search(text[: j + 1])):
        k = quantifier.start() - 1
        while text[k].isspace():
            k -= 1
        return _matching(text, k, "()") if text[k] == ")" else None
    if text[j] in "->":  # a relationship: -[..]->, <-[..]-, -[..]-, -->, <--
        k = j - (2 if text[j] == ">" else 1)
        if k >= 0 and text[k] == "]":
            k = _matching(text, k, "[]") - 1
        while k >= 0 and text[k] in "-<":
            k -= 1
        while k >= 0 and text[k].isspace():
            k -= 1
        return _matching(text, k, "()") if k >= 0 and text[k] == ")" else None
    return None


def unanchored_paths(statement: str) -> list[str]:
    """Quantified paths whose first node is neither matched before nor looked up by its key."""
    text = code(statement)
    found = []
    for quantifier in _QUANTIFIER.finditer(text):
        first = _matching(text, quantifier.start(), "()")
        while (before := _step_back(text, first)) is not None:
            first = before
        node = _NODE.match(text, first)
        keyed = node is not None and node.group(2) is not None and _KEYED.search(node.group(2)) is not None
        name = node.group(1) if node is not None else None
        bound = name is not None and re.search(rf"(?<![\w.$]){name}\b", text[:first]) is not None
        if not (keyed or bound):
            found.append(" ".join(text[first : quantifier.end()].split()))
    return found


def test_every_quantified_path_starts_from_its_bound_end(catalogue: Catalog) -> None:
    found = {q.id: paths for q in _queries(catalogue) if (paths := unanchored_paths(q.statement))}
    assert not found


def test_paths_are_quantified_path_patterns(catalogue: Catalog) -> None:
    assert not [q.id for q in _queries(catalogue) if _OLD_RANGE.search(code(q.statement))]


# --- Ids, kinds and joins -----------------------------------------------------------------------------

_UNLABELLED_ID = re.compile(r"\(\s*(?:[A-Za-z_]\w*\s*)?\{\s*id\s*:")
_FIRST_LABEL = re.compile(r"\blabels\s*\([^()]*\)\s*\[|\bhead\s*\(\s*labels\s*\(")
_RULE_ID_FILTER = re.compile(r"\brule_id\s*(?:=|<>|\bIN\b)|\{[^{}]*\brule_id\s*:")
_NODE_JOIN = re.compile(r"\(\s*\w*\s*(?::\w+)+\s*\{[^{}]*?\b\w+\s*:\s*(?:coalesce\(\s*)?([A-Za-z_]\w*\.\w+)")
_WHERE_JOIN = re.compile(r"\b[A-Za-z_]\w*\.id\s*(?:=|\bIN\b)\s*(?:coalesce\(\s*)?([A-Za-z_]\w*\.\w+)")
_UNWIND_JOIN = re.compile(r"\bUNWIND\s+(?:coalesce\(\s*)?([A-Za-z_]\w*\.\w+)")

_NO_CARD_ZONES = "a card's zones: no relationship from InboxItem to Zone"
_NO_CARD_BUILDING = "a card's building: no relationship from InboxItem to Building"
_NO_WORK_ORDER = "a card's work order: no relationship from InboxItem to Intervention"
_NO_POINT_PART = "a point's part: no relationship from Point to the part it measures"
_NO_CARD_NOTES = "a card's notes: no relationship from InboxItem to Feedback"
JOINS: dict[tuple[str, str], str] = {
    ("agent_inbox", "c.note_ids"): _NO_CARD_NOTES,
    ("agent_memory_trail", "c.note_ids"): _NO_CARD_NOTES,
    ("web_audit_events", "c.building"): _NO_CARD_BUILDING,
    ("web_savings_outcomes", "o.whole_building_meter"): "an outcome's whole-building meter: no relationship",
    ("web_savings_waiting", "i.id"): _NO_WORK_ORDER,
    ("web_today_context", "c.building"): _NO_CARD_BUILDING,
    ("web_today_context", "c.work_order"): _NO_WORK_ORDER,
    ("web_today_context", "c.zones"): _NO_CARD_ZONES,
    ("web_today_outcome", "c.work_order"): _NO_WORK_ORDER,
    ("web_today_outcome", "c.zones"): _NO_CARD_ZONES,
    ("web_today_path", "c.zones"): _NO_CARD_ZONES,
    **{
        (rule, "p.part"): _NO_POINT_PART
        for rule in (
            "ahu_cooling_on_weekend",
            "ahu_cooling_ramadan_offhours",
            "ahu_cooling_valve_not_closing",
            "ahu_cooling_valve_not_tracking",
            "ahu_fan_on_unoccupied",
            "ahu_mat_not_oat_full_economizer",
            "ahu_mat_outside_oa_ra_range",
            "ahu_oa_damper_feedback_mismatch",
            "ahu_oa_fraction_off_minimum",
            "ahu_sat_above_mat_coil_off",
            "ahu_sat_below_mat_valve_closed",
            "ahu_sat_high_cooling_saturated",
            "vav_damper_feedback_mismatch",
            "zone_too_cold",
            "zone_too_warm",
        )
    },
}
"""The property joins no relationship can replace yet: (query, ``var.prop``) to the relationship
the graph lacks. A join not listed fails, so a new one is a relationship walk or a reviewed entry."""


def property_joins(statement: str) -> set[str]:
    """The ``var.prop`` values a node is looked up by, an id is compared with, or a list is unwound from."""
    text = code(statement)
    return {m.group(1) for pattern in (_NODE_JOIN, _WHERE_JOIN, _UNWIND_JOIN) for m in pattern.finditer(text)}


def test_ids_are_looked_up_under_a_label(catalogue: Catalog) -> None:
    assert not [q.id for q in _queries(catalogue) if _UNLABELLED_ID.search(code(q.statement))]


def test_a_nodes_kind_is_its_primary_label(catalogue: Catalog) -> None:
    assert not [q.id for q in _queries(catalogue) if _FIRST_LABEL.search(code(q.statement))]


def test_a_findings_rule_is_its_detected_by_relationship(catalogue: Catalog) -> None:
    assert not [q.id for q in _queries(catalogue) if _RULE_ID_FILTER.search(code(q.statement))]


def test_property_joins_are_only_the_listed_ones(catalogue: Catalog) -> None:
    found = {(q.id, join) for q in _queries(catalogue) for join in property_joins(q.statement)}
    assert found == set(JOINS)


# --- Searches, parameters, bounds ---------------------------------------------------------------------

_SEARCH = re.compile(r"\bSEARCH\s+(\w+)\s+IN\s*\(", re.IGNORECASE)
_SCORE = re.compile(r"\s*SCORE\s+AS\s+\w+", re.IGNORECASE)
_CLAUSE = re.compile(r"\b(?:OPTIONAL\s+MATCH|MATCH|WITH|RETURN|UNWIND|ORDER\s+BY|WHERE)\b", re.IGNORECASE)


def late_search_filters(statement: str) -> list[str]:
    """``WHERE`` clauses on a search's matches anywhere but right after its ``SCORE AS``.

    A search reaches to the end of the block it is written in, no further. A ``WHERE`` inside a
    search's own parentheses is the index's filter, the earliest place there is, and is not late.
    """
    text = code(statement)
    depths = _brace_depths(text)
    searches = list(_SEARCH.finditer(text))
    spans = [(m.end() - 1, _matching(text, m.end() - 1, "()")) for m in searches]
    late = []
    for search, (_, closed) in zip(searches, spans, strict=True):
        score = _SCORE.match(text, closed + 1)
        assert score is not None, "a SEARCH without SCORE AS"
        level = depths[search.start()]
        block_end = next((i for i in range(score.end(), len(text)) if depths[i] < level), len(text))
        clauses = [
            m
            for m in _CLAUSE.finditer(text, score.end(), block_end)
            if depths[m.start()] == level and not any(a < m.start() < b for a, b in spans)
        ]
        for i, clause in enumerate(clauses):
            right_after = i == 0 and not text[score.end() : clause.start()].strip()
            body = text[clause.start() : clauses[i + 1].start() if i + 1 < len(clauses) else block_end]
            if (
                body.upper().startswith("WHERE")
                and not right_after
                and re.search(rf"\b{search.group(1)}\.", body)
            ):
                late.append(" ".join(body.split()))
    return late


def unbounded_collects(statement: str) -> list[str]:
    """``COLLECT {}`` subqueries without a ``LIMIT`` of their own (one in a nested body does not count)."""
    text = code(statement)
    depths = _brace_depths(text)
    found = []
    for collect in re.finditer(r"\bCOLLECT\s*\{", text):
        open_at = collect.end() - 1
        close_at = _matching(text, open_at, "{}")
        own = [
            m
            for m in re.finditer(r"\bLIMIT\b", text[open_at:close_at])
            if depths[open_at + m.start()] == depths[open_at] + 1
        ]
        if not own:
            found.append(" ".join(text[collect.start() : close_at + 1].split())[:80])
    return found


_ID_LIST_LOOKUP = re.compile(
    r"\b(OPTIONAL\s+)?MATCH\s*\(\s*([A-Za-z_]\w*)\s*:[^()]*\)[^\n]*\n?\s*WHERE\s+\2\.id\s+IN\s+(?!\$)"
)


def id_list_lookups(statement: str) -> list[str]:
    """Plain ``MATCH`` clauses that find a node by testing its id against a list the row holds."""
    text = code(statement)
    return [" ".join(m.group(0).split()) for m in _ID_LIST_LOOKUP.finditer(text) if not m.group(1)]


_START = re.compile(r"(?<![\w.$])start\b(?!\s*:)")
_TEMPLATE = re.compile(r"%\(|%s\b|\{\d+\}|\$\{")


def test_searches_are_narrowed_right_after_their_score(catalogue: Catalog) -> None:
    found = {q.id: late for q in _queries(catalogue) if (late := late_search_filters(q.statement))}
    assert not found


def test_every_collect_subquery_in_the_catalogue_is_bounded(catalogue: Catalog) -> None:
    """``--safe`` refuses a ``COLLECT {}`` without its own ``LIMIT``; tests/test_catalog.py proves
    that none of them cuts a row."""
    found = {q.id: c for q in catalogue.of_kind("catalog") if (c := unbounded_collects(q.statement))}
    assert not found


def test_the_catalogue_finds_an_id_list_by_key_lookups(catalogue: Catalog) -> None:
    """``UNWIND ids AS id MATCH (x:Label {id: id})`` seeks the key once per id, and its plan names the
    index. ``MATCH (x:Label) WHERE x.id IN ids`` reaches the same index in 1.4 (with 200,000 notes in
    the hotel, the inbox's note lookup took about 1 ms in both forms), but its plan reads as a
    filtered expand, so the plan table cannot tell it from a scan. ``OPTIONAL MATCH`` keeps the
    ``IN`` form, since unwinding an empty list would drop the row; so does a ``$parameter`` list,
    which the planner seeks directly (unwound, it starts elsewhere: see fdd_shared_cause)."""
    found = {q.id: f for q in catalogue.of_kind("catalog") if (f := id_list_lookups(q.statement))}
    assert not found


def test_catalogue_entries_take_parameters_only(catalogue: Catalog) -> None:
    """No text templating: every input is a ``$parameter`` the entry declares."""
    for query in catalogue.of_kind("catalog"):
        text = code(query.statement)
        assert not _TEMPLATE.search(text), query.id
        assert set(re.findall(r"\$(\w+)", text)) == set(query.params), query.id


def test_no_variable_is_named_start(catalogue: Catalog) -> None:
    """``start`` reads as the start of a path in a plan or an error; name the node for what it is."""
    assert not [q.id for q in _queries(catalogue) if _START.search(code(q.statement))]


def test_each_rule_catches_the_form_it_forbids() -> None:
    anchored = "MATCH (z:Zone {id: $id}) MATCH (z) (()<-[:FEEDS]-()){1,4} (up) RETURN up.id LIMIT 5"
    unanchored = "MATCH (z:Zone {id: $id}) MATCH (up) (()-[:FEEDS]->()){1,4} (z) RETURN up.id LIMIT 5"
    via = "MATCH (z:Zone {id: $id}) MATCH (u:AHU)-[:FEEDS]->(:VAV) (()-[:SERVES]->()){1,2} (z) RETURN u.id"
    assert unanchored_paths(anchored) == []
    assert unanchored_paths(unanchored) == ["(up) (()-[:FEEDS]->()){1,4}"]
    assert unanchored_paths(via) == ["(u:AHU)-[:FEEDS]->(:VAV) (()-[:SERVES]->()){1,2}"]
    assert (
        unanchored_paths("MATCH (m:ModelVersion {id: $m}) (()-[:DERIVED_FROM]->()){0,9} (a) RETURN a") == []
    )
    assert _OLD_RANGE.search("MATCH (z:Zone {id: $id})<-[:FEEDS*1..4]-(up) RETURN up.id LIMIT 5")
    assert _UNLABELLED_ID.search("MATCH (x {id: $id}) RETURN x.id")
    assert _FIRST_LABEL.search("MATCH (x:Addressable {id: $id}) RETURN labels(x)[0] AS kind")
    assert _RULE_ID_FILTER.search("MATCH (f:Fault {rule_id: $rule}) RETURN f.id LIMIT 5")
    assert property_joins("MATCH (c:InboxItem) MATCH (b:Building {id: c.building}) RETURN b.id") == {
        "c.building"
    }
    unwound = "MATCH (c:InboxItem) UNWIND coalesce(c.zones, []) AS id MATCH (z:Zone {id: id}) RETURN z.id"
    assert property_joins(unwound) == {"c.zones"}
    in_list = "MATCH (c:InboxItem) RETURN COLLECT { MATCH (z:Zone)\n WHERE z.id IN c.zones RETURN z LIMIT 9 }"
    assert id_list_lookups(in_list) == ["MATCH (z:Zone) WHERE z.id IN"]
    assert id_list_lookups(unwound) == []
    assert id_list_lookups("MATCH (c:InboxItem) OPTIONAL MATCH (z:Zone) WHERE z.id IN c.zones RETURN z") == []
    assert id_list_lookups("MATCH (f:Finding) WHERE f.id IN $findings RETURN f.id") == []
    late = (
        "MATCH (f:Fault) SEARCH f IN (FULLTEXT INDEX fault_text FOR $text LIMIT 5) SCORE AS score "
        "MATCH (f)-[:ON]->(eq) WHERE f.status = 'open' RETURN f.id"
    )
    assert late_search_filters(late) == ["WHERE f.status = ' '"]
    two_blocks = (
        "RETURN COLLECT { MATCH (e:SearchEntry) SEARCH e IN (FULLTEXT INDEX t FOR $text LIMIT 5) "
        "SCORE AS score WHERE e.kind IN $kinds RETURN e LIMIT 5 } AS words, "
        "COLLECT { MATCH (e:SearchEntry) SEARCH e IN (VECTOR INDEX v FOR $vector WHERE e.kind IN $kinds "
        "LIMIT 5) SCORE AS score RETURN e LIMIT 5 } AS near"
    )
    assert late_search_filters(two_blocks) == []
    late_in_block = two_blocks.replace(
        "RETURN e LIMIT 5 } AS near", "MATCH (e)-->(x) WHERE e.title <> $text RETURN e LIMIT 5 } AS near"
    )
    assert late_search_filters(late_in_block) == ["WHERE e.title <> $text"]
    assert unbounded_collects(
        "RETURN COLLECT { MATCH (z:Zone) RETURN COLLECT { MATCH (r:Room) RETURN r LIMIT 5 } }"
    )
    assert _START.search("MATCH (start:Zone {id: $id}) RETURN start.id")


# --- Same rows as the earlier forms -------------------------------------------------------------------


@pytest.fixture(scope="module")
def stores() -> Iterator[dict[str, relate.Connection]]:
    """The committed bundles, opened read-only (a writable open rewrites one)."""
    names = (CAMPUS, HOTEL, LBNL, FEDERATION)
    missing = [name for name in names if not (STORES / f"{name}.rl").exists()]
    if missing:
        pytest.skip(f"committed stores not built: {missing}")
    connections = {name: relate.connect(str(STORES / f"{name}.rl"), read_only=True) for name in names}
    yield connections
    for connection in connections.values():
        connection.close()


def earlier(statement: str, swaps: tuple[tuple[str, str], ...]) -> str:
    """The statement with each current fragment put back to its earlier form (whitespace aside)."""
    for now, before in swaps:
        pattern = r"\s+".join(map(re.escape, now.split()))
        found = list(re.finditer(pattern, statement))
        assert len(found) == 1, f"{now!r} is in the statement {len(found)} times"
        statement = statement[: found[0].start()] + before + statement[found[0].end() :]
    return statement


_UNIT_KINDS = "n:CoolingPlant OR n:ETS OR n:AHU OR n:MAU OR n:VAV OR n:FCU OR n:Zone OR n:Room OR n:Building"
_EVERY_UNIT = f"MATCH (n) WHERE {_UNIT_KINDS} RETURN {{id: n.id}} AS p"
_UNITS_BY_KIND = (
    f"MATCH (n) WHERE {_UNIT_KINDS} WITH n.primary_label AS kind, n ORDER BY n.id "
    "WITH kind, collect(n)[..3] AS some UNWIND some AS n RETURN {id: n.id} AS p"
)
_EVERY_FAULT = "MATCH (f:Fault) RETURN {fault: f.id} AS p"
_FAULTS_BY_KIND = (
    "MATCH (f:Fault)-[:ON]->(eq) WITH eq.primary_label AS kind, f ORDER BY f.id "
    "WITH kind, collect(f)[..3] AS some UNWIND some AS f RETURN {fault: f.id} AS p"
)
_EVERY_RULE = "MATCH (r:Rule) RETURN {rule: r.id} AS p"
_ALL_RULES = "RETURN {equipment: null} AS p"
_SIGNATURES = "MATCH (c:Client) WHERE c.signature IS NOT NULL RETURN {signature: c.signature, k: 7} AS p"
_SUPPLY = "SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES"
_UP = "SUPPLIES_ETS|SERVES_BUILDING|CHW_SUPPLIES|FEEDS|SERVES|HAS_ROOM"
_IN_BUILDING = "EXISTS { (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b) }"
_EVERY_BUILDING_AND_SITE = (
    "UNWIND [null] + COLLECT { MATCH (b:Building) RETURN b.id ORDER BY b.id } AS building "
    "RETURN {building: building, limit: 500} AS p"
)
_NOTE_LOOKUP = (
    "UNWIND coalesce(c.note_ids, []) AS note MATCH (n:Feedback {id: note})-[:ABOUT]->(x)",
    "MATCH (n:Feedback)-[:ABOUT]->(x) WHERE n.id IN coalesce(c.note_ids, [])",
)

REWRITES: dict[str, tuple[tuple[tuple[str, str], ...], dict[str, str]]] = {
    "agent_campus_overview": (
        (
            (
                "OPTIONAL MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)<-[:SYMPTOM_IN]-(f:Fault) "
                "WITH b, ets, count(DISTINCT CASE WHEN f.status = 'open' THEN f END) AS open_faults, "
                "count(DISTINCT CASE WHEN f.status = 'resolved' THEN f END) AS resolved_faults",
                "",
            ),
            (
                "open_faults, resolved_faults",
                f"COUNT {{ MATCH (f:Fault {{status: 'open'}}) WHERE {_IN_BUILDING} }} AS open_faults, "
                f"COUNT {{ MATCH (f:Fault {{status: 'resolved'}}) WHERE {_IN_BUILDING} }} AS resolved_faults",
            ),
        ),
        {
            CAMPUS: "RETURN {limit: 100} AS p",
            HOTEL: "RETURN {limit: 100} AS p",
            LBNL: "RETURN {limit: 100} AS p",
        },
    ),
    "agent_inbox": (
        (_NOTE_LOOKUP,),
        {
            CAMPUS: _EVERY_BUILDING_AND_SITE,
            HOTEL: _EVERY_BUILDING_AND_SITE,
        },
    ),
    "agent_equipment": (
        (
            ("MATCH (e:Addressable {id: $id})", "MATCH (e {id: $id})"),
            (
                "OPTIONAL MATCH (e) (()<-[:HAS_FLOOR|HAS_ZONE|HAS_ROOM]-()){1,3} (b:Building)",
                "OPTIONAL MATCH (b:Building)-[:HAS_FLOOR|HAS_ZONE|HAS_ROOM*1..3]->(e)",
            ),
            (
                "OPTIONAL MATCH (e)<-[:CHW_SUPPLIES]-(:ETS)-[:SERVES_BUILDING]->(served:Building)",
                "OPTIONAL MATCH (served:Building)<-[:SERVES_BUILDING]-(:ETS)-[:CHW_SUPPLIES]->(e)",
            ),
            (
                "OPTIONAL MATCH (e)-[:SERVES_BUILDING]->(direct:Building)",
                "OPTIONAL MATCH (direct:Building)<-[:SERVES_BUILDING]-(e)",
            ),
            (
                f"MATCH (e) (()<-[:{_UP}]-()){{1,5}} (up)",
                f"MATCH (up)-[:{_UP}*1..5]->(e)",
            ),
            (
                f"MATCH (e) (()-[:{_SUPPLY}]->()){{1,4}} (z:Zone)",
                f"MATCH (e)-[:{_SUPPLY}*1..4]->(z:Zone)",
            ),
        ),
        {CAMPUS: _EVERY_UNIT, LBNL: _EVERY_UNIT, HOTEL: _UNITS_BY_KIND},
    ),
    "agent_ets_capacity": (
        (
            (
                "MATCH (e)<-[:ON]-(f:Fault)-[:DETECTED_BY]->(:Rule {id: 'ets_low_delta_t'})",
                "MATCH (f:Fault {rule_id: 'ets_low_delta_t'})-[:ON]->(e)",
            ),
        ),
        {
            CAMPUS: "MATCH (e:ETS) RETURN {ets: e.id, since: '2024-01-01', until: '2026-12-31'} AS p",
            HOTEL: "RETURN {ets: null, since: '2024-01-01', until: '2026-12-31'} AS p",
        },
    ),
    "agent_fault_detail": (
        # The earlier text had no order between supply chains of one length; both forms get the current one.
        (
            (
                f"OPTIONAL MATCH path = (eq) (()<-[:{_SUPPLY}]-()){{0,4}} (:CoolingPlant) "
                "WITH f, eq, r, path "
                "ORDER BY length(path) DESC, [n IN nodes(path) | n.primary_label], [n IN nodes(path) | n.id]",
                f"OPTIONAL MATCH path = (:CoolingPlant)-[:{_SUPPLY}*0..4]->(eq) WITH f, eq, r, path "
                "ORDER BY length(path) DESC, [n IN reverse(nodes(path)) | n.primary_label], "
                "[n IN reverse(nodes(path)) | n.id]",
            ),
            (
                "[n IN reverse(nodes(path)) | n.id] END AS supply_path",
                "[n IN nodes(path) | n.id] END AS supply_path",
            ),
            ("MATCH (eq) (()<-[:FEEDS|SERVES]-()){0,2} (u)", "MATCH (u)-[:FEEDS|SERVES*0..2]->(eq)"),
        ),
        {CAMPUS: _EVERY_FAULT, LBNL: _EVERY_FAULT, HOTEL: _FAULTS_BY_KIND},
    ),
    "agent_faults": (
        (("EXISTS { MATCH (f)-[:DETECTED_BY]->(:Rule {id: $rule}) }", "f.rule_id = $rule"),),
        dict.fromkeys(
            (CAMPUS, HOTEL, LBNL),
            "MATCH (r:Rule) RETURN {building: null, rule: r.id, status: null, since: null, until: null, "
            "limit: 1000} AS p",
        ),
    ),
    "agent_zone_occupancy": (
        (
            (
                "OPTIONAL MATCH (z) (()<-[:FEEDS|SERVES]-()){1,2} (unit)",
                "OPTIONAL MATCH (unit)-[:FEEDS|SERVES*1..2]->(z)",
            ),
            (
                "MATCH (z)<-[:ON]-(f:Fault)-[:DETECTED_BY]->(:Rule {id: 'zone_overcooled_unscheduled'})",
                "MATCH (f:Fault {rule_id: 'zone_overcooled_unscheduled'})-[:ON]->(z)",
            ),
            (
                "MATCH (z)<-[:ON]-(f:Fault)-[:DETECTED_BY]->(:Rule {id: 'zone_too_cold'})",
                "MATCH (f:Fault {rule_id: 'zone_too_cold'})-[:ON]->(z)",
            ),
            ("MATCH (z)<-[:ON]-(f:Fault {status: 'open'})", "MATCH (f:Fault {status: 'open'})-[:ON]->(z)"),
        ),
        dict.fromkeys((CAMPUS, HOTEL, LBNL), "MATCH (b:Building) RETURN {building: b.id, limit: 500} AS p"),
    ),
    "fdd_blast_radius": (
        (
            (
                "EXISTS { MATCH (zf)-[:DETECTED_BY]->(r:Rule) WHERE r.id IN $rules }",
                "zf.rule_id IN $rules",
            ),
            (
                "MATCH (z) (()<-[:SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS]-()){1,4} (up)",
                "MATCH (up) (()-[:SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS]->()){1,4} (z)",
            ),
            (
                "MATCH (up)<-[:ON]-(:Fault {status: 'open'})-[:DETECTED_BY]->(r:Rule) RETURN DISTINCT r.id",
                "MATCH (own:Fault {status: 'open'})-[:ON]->(up) RETURN DISTINCT own.rule_id",
            ),
        ),
        {
            CAMPUS: "RETURN {building: null, rules: null, limit: 500} AS p UNION ALL "
            "MATCH (b:Building) RETURN {building: b.id, rules: null, limit: 500} AS p UNION ALL "
            "MATCH (r:Rule) RETURN {building: null, rules: [r.id], limit: 500} AS p",
            LBNL: "RETURN {building: null, rules: null, limit: 500} AS p",
            HOTEL: "RETURN {building: null, rules: null, limit: 500} AS p",
        },
    ),
    "fdd_fault_context": (
        (
            (
                f"MATCH p = (eq) (()<-[:{_SUPPLY}]-()){{1,4}} (up)",
                f"MATCH p = (up) (()-[:{_SUPPLY}]->()){{1,4}} (eq)",
            ),
        ),
        {CAMPUS: _EVERY_FAULT, LBNL: _EVERY_FAULT, HOTEL: _FAULTS_BY_KIND},
    ),
    "fl_contamination": (
        (
            (
                "MATCH (origin) (()<-[:DERIVED_FROM]-()){0,300} (affected:ModelVersion)",
                "MATCH (origin)<-[:DERIVED_FROM*0..300]-(affected:ModelVersion)",
            ),
        ),
        {FEDERATION: "MATCH (c:Client) UNWIND [1, 2, 3] AS round RETURN {client: c.id, round: round} AS p"},
    ),
    "fl_model_lineage": (
        (
            (
                "(model:ModelVersion {id: $model}) (()-[:DERIVED_FROM]->()){0,300} (ancestor:ModelVersion)",
                "(model:ModelVersion {id: $model})-[:DERIVED_FROM*0..300]->(ancestor:ModelVersion)",
            ),
        ),
        {FEDERATION: "MATCH (m:ModelVersion) WITH m ORDER BY m.id LIMIT 60 RETURN {model: m.id} AS p"},
    ),
    "fl_similar_clients": (
        (
            (
                "(:ModelVersion) (()-[:DERIVED_FROM]->()){0,1} (m:ModelVersion {kind: 'cluster'})",
                "(:ModelVersion)-[:DERIVED_FROM*0..1]->(m:ModelVersion {kind: 'cluster'})",
            ),
        ),
        {FEDERATION: _SIGNATURES},
    ),
    "web_today_context": (
        (
            (
                "OPTIONAL MATCH (z:Zone) WHERE z.id IN coalesce(c.zones, []) "
                "OPTIONAL MATCH (z)<-[:HAS_ZONE]-(fl:Floor)",
                "OPTIONAL MATCH (fl:Floor)-[:HAS_ZONE]->(z:Zone) WHERE z.id IN coalesce(c.zones, [])",
            ),
        ),
        {CAMPUS: "RETURN {limit: 500} AS p", HOTEL: "RETURN {limit: 500} AS p"},
    ),
    "web_today_path": (
        # The campus has one supply chain per unit, so the shortest is the longest the earlier text took.
        # A hotel guest room has two of one length (its fan-coil unit, the corridor's fresh-air unit):
        # the earlier text took either, in the engine's order; the current one takes the first by kind.
        (
            (
                f"OPTIONAL MATCH up = ALL SHORTEST (unit) (()<-[:{_SUPPLY}]-()){{1,6}} (:CoolingPlant) "
                "WITH c, f, unit, up ORDER BY [n IN nodes(up) | n.primary_label], [n IN nodes(up) | n.id]",
                f"OPTIONAL MATCH up = (unit)<-[:{_SUPPLY}*1..4]-(:CoolingPlant) "
                "WITH c, f, unit, up ORDER BY length(up) DESC",
            ),
        ),
        {CAMPUS: "MATCH (c:InboxItem) RETURN {card: c.id} AS p"},
    ),
    **{
        rule: (
            (
                (
                    "MATCH (z) (()<-[:FEEDS|SERVES]-()){1,2} (unit)",
                    "MATCH (unit) (()-[:FEEDS|SERVES]->()){1,2} (z)",
                ),
            ),
            {CAMPUS: _ALL_RULES, LBNL: _ALL_RULES},
        )
        for rule in ("zone_overcooled_unscheduled", "zone_too_cold", "zone_too_warm")
    },
    **{
        rule: (
            (
                (
                    "WITH ahu, head(collect(DISTINCT b)) AS building, head(collect(DISTINCT site)) AS site "
                    "WHERE coalesce(building.use_type, '') <> 'hotel' WITH ahu, building AS b, site,",
                    "WITH ahu, head(collect(DISTINCT b)) AS b, head(collect(DISTINCT site)) AS site "
                    "WHERE coalesce(b.use_type, '') <> 'hotel' WITH ahu, b, site,",
                ),
            ),
            {CAMPUS: _ALL_RULES, HOTEL: _ALL_RULES},
        )
        for rule in ("ahu_cooling_on_weekend", "ahu_cooling_ramadan_offhours")
    },
    "check_building_without_cooling_source": (
        (
            (
                "MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone) (()<-[:FEEDS|SERVES]-()){1,2} (unit)"
                "<-[:CHW_SUPPLIES]-(:Chiller)",
                "MATCH (:Chiller)-[:CHW_SUPPLIES]->(unit) (()-[:FEEDS|SERVES]->()){1,2} (:Zone)"
                "<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b)",
            ),
        ),
        dict.fromkeys((CAMPUS, HOTEL, LBNL), "RETURN {} AS p"),
    ),
    "check_supersedes_same_label": (
        (
            (
                "MATCH (a)-[:SUPERSEDES]->() WITH DISTINCT a WHERE EXISTS",
                "MATCH (a) WHERE EXISTS { (a)-[:SUPERSEDES]->() } AND EXISTS",
            ),
        ),
        dict.fromkeys((CAMPUS, HOTEL), "RETURN {} AS p"),
    ),
}
"""For each rewritten query: (current fragment, earlier fragment) pairs, and per store a statement
returning its parameter sets as ``p``. Where an old form is slow on the hotel (seconds per call), the
hotel runs a few calls of each kind."""


def _rows(db: relate.Connection, statement: str, params: dict[str, Any]) -> str:
    return json.dumps(
        [dict(r) for r in db.execute(statement, params).fetchall()], default=str, sort_keys=True
    )


def _params(value: Any) -> dict[str, Any]:
    return {k: list(v.values) if isinstance(v, relate.Vector) else v for k, v in dict(value).items()}


@pytest.mark.parametrize("query_id", sorted(REWRITES))
def test_the_rewrite_returns_the_rows_of_the_earlier_form(
    query_id: str, catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    statement = catalogue.get(query_id).statement
    swaps, cases = REWRITES[query_id]
    before = earlier(statement, swaps)
    checked = 0
    for store, derive in cases.items():
        db = stores[store]
        for case in db.execute(derive).fetchall():
            params = _params(case["p"])
            assert _rows(db, statement, params) == _rows(db, before, params), f"{store}: {params}"
            checked += 1
    assert checked, f"no parameter sets for {query_id}"


def test_the_earlier_forms_break_the_rules(catalogue: Catalog) -> None:
    """Each earlier form is one the static rules above refuse, apart from those only the planner
    flags (an all-nodes scan, a deprecated form: tests/perf/test_query_plans.py) or that only cost more."""
    planner_or_cost = {
        "agent_campus_overview",
        "ahu_cooling_on_weekend",
        "ahu_cooling_ramadan_offhours",
        "check_supersedes_same_label",
        "web_today_context",
    }
    for query_id, (swaps, _) in REWRITES.items():
        if query_id in planner_or_cost:
            continue
        before = earlier(catalogue.get(query_id).statement, swaps)
        text = code(before)
        assert (
            unanchored_paths(before)
            or _OLD_RANGE.search(text)
            or _UNLABELLED_ID.search(text)
            or _RULE_ID_FILTER.search(text)
            or id_list_lookups(before)
        ), query_id


_NOTES = """
MATCH (c:InboxItem) WHERE c.zone IS NOT NULL
WITH c ORDER BY c.rank LIMIT 4
MATCH (z:Zone {id: c.zone})
WITH collect([c, z]) AS cards
UNWIND range(0, size(cards) - 1) AS i
WITH cards[i][0] AS c, cards[i][1] AS z, i
UNWIND range(0, i % 3) AS k
CREATE (n:Feedback:Addressable {id: 'F-test-' + toString(i) + '-' + toString(k), primary_label: 'Feedback',
        kind: 'note', text: 'Note ' + toString(k) + '.', by_role: 'facility-manager', scope: 'zone',
        source_command: 'cmd-test-' + toString(i) + '-' + toString(k),
        valid_from: datetime('2026-12-01T09:00:00+03:00') + duration({hours: k}),
        recorded_at: datetime('2026-12-01T09:00:00+03:00') + duration({hours: k})})-[:ABOUT]->(z)
WITH c, z, collect(n.id) AS ids
CREATE (:Feedback:Addressable {id: 'F-test-closed-' + c.id, primary_label: 'Feedback', kind: 'note',
        text: 'Retracted.', by_role: 'engineer', scope: 'zone', source_command: 'cmd-test-closed-' + c.id,
        valid_from: datetime('2026-11-01T09:00:00+03:00'), recorded_at: datetime('2026-11-01T09:00:00+03:00'),
        closed_at: datetime('2026-11-02T09:00:00+03:00'), closed_reason: 'retracted'})-[:ABOUT]->(z)
SET c.note_ids = ids
"""
"""On four cards, one to three notes in force about the card's zone (listed in the card's
``note_ids``) and a retracted one about the same zone (not listed)."""


def test_the_note_lookup_returns_the_notes_of_the_earlier_form(catalogue: Catalog, tmp_path: Path) -> None:
    """The committed stores hold no notes yet, so the inbox's note lookup is compared on copies
    that do."""
    statement = catalogue.get("agent_inbox").statement
    before = earlier(statement, (_NOTE_LOOKUP,))
    for store in (CAMPUS, HOTEL):
        if not (STORES / f"{store}.rl").exists():
            pytest.skip(f"committed store not built: {store}")
        copy = tmp_path / f"{store}.rl"
        shutil.copyfile(STORES / f"{store}.rl", copy)
        db = relate.connect(str(copy))
        try:
            db.execute(_NOTES).consume()
            shown = 0
            for case in db.execute(_EVERY_BUILDING_AND_SITE).fetchall():
                params = _params(case["p"])
                assert _rows(db, statement, params) == _rows(db, before, params), f"{store}: {params}"
                shown += sum(len(r["notes"]) for r in db.execute(statement, params).fetchall())
            assert shown, f"{store}: no card showed a note"
        finally:
            db.close()


# --- The search filter --------------------------------------------------------------------------------

SEARCHES = {
    CAMPUS: [
        {"text": "cold", "building": None, "status": "open", "limit": 5},
        {"text": "zone OR ahu", "building": "QA-DOH-LH", "status": None, "limit": 5},
        {"text": "zone OR ahu OR cold OR warm", "building": None, "status": "resolved", "limit": 10},
    ],
    HOTEL: [
        {"text": "room", "building": None, "status": "open", "limit": 5},
        {"text": "guest OR room OR corridor", "building": "QA-DOH-HTL", "status": "resolved", "limit": 10},
    ],
}
"""Searches whose filters keep fewer matches than the unfiltered best ``limit``."""

_SEARCH_FILTER = (
    "WHERE ($status IS NULL OR f.status = $status) AND ($building IS NULL OR EXISTS { "
    "MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building {id: $building}) })"
)
_AFTER_SEARCH = (
    (_SEARCH_FILTER, ""),
    (
        "} AS buildings",
        "} AS buildings WHERE ($building IS NULL OR $building IN buildings) "
        "AND ($status IS NULL OR f.status = $status)",
    ),
)
"""The earlier text: the filters applied after the search had already taken its best ``limit``."""


def _misses(db: relate.Connection, statement: str, searches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The searches whose rows are not the best ``limit`` matches that pass the filters."""
    missed = []
    for search in searches:
        every = db.execute(
            statement, search | {"building": None, "status": None, "limit": 100_000}
        ).fetchall()
        passing = [
            r["fault"]
            for r in every
            if (search["status"] is None or r["status"] == search["status"])
            and (search["building"] is None or search["building"] in r["buildings"])
        ]
        got = [r["fault"] for r in db.execute(statement, search).fetchall()]
        if got != passing[: search["limit"]]:
            missed.append(search)
    return missed


def test_search_filters_narrow_the_matches_before_the_limit(
    catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    """A filtered search returns its best ``limit`` matches that pass the filters; the earlier
    text filtered the best ``limit`` matches of all and returned fewer, often none."""
    statement = catalogue.get("fdd_fault_search").statement
    before = earlier(statement, _AFTER_SEARCH)
    for store, searches in SEARCHES.items():
        assert _misses(stores[store], statement, searches) == [], store
        assert _misses(stores[store], before, searches) == searches, store
