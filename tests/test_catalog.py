"""The query catalogue: parsing, validation, statement matching, and the Relate 1.4 rules it keeps.

Every ``COLLECT {}`` subquery carries a ``LIMIT`` of its own: Relate's ``--safe`` mode, which
every agent server runs, refuses one without, even under an outer ``LIMIT``. Each bound sits
above the largest list the domain can produce (a site's zones, a zone's rooms, ten years of
days) and is stated in the entry's ``returns``; the store tests show that no bound cuts a list
in the committed stores, so the bounded text returns exactly what the unbounded one did.
"""

from __future__ import annotations

import itertools
import json
import re
import tomllib
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.catalog import Catalog, CatalogError, normalise, statement_params

REPO = Path(__file__).resolve().parents[1]
STORES = REPO / "stores"
CAMPUS, LBNL, FEDERATION, HOTEL = "qa-doh-campus", "lbnl-ahu", "federation", "qa-doh-hotel"
PORTFOLIO = "qa-doh-portfolio"
"""The 2026 campus (the longest data and the ledger), the LBNL AHU (the most faults and points on
one unit), the federation, the hotel (the guest rooms) and the portfolio (both sites added up):
between them the largest lists every catalogue entry can return."""

_STRING = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
_COLLECT = re.compile(r"\bCOLLECT\s*\{", re.IGNORECASE)
_LIMIT = re.compile(r"\bLIMIT\s+\d+\b", re.IGNORECASE)

GOOD = """// ---
// id: zones_of_ahu
// title: Zones served by an AHU
// description: Every zone downstream of one air handler.
// params:
//   ahu: AHU id
// ---
MATCH (:AHU {id: $ahu})-[:FEEDS]->(:VAV)-[:SERVES]->(z:Zone)
RETURN z.id AS zone
LIMIT 100
"""


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_header_and_statement(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/zones_of_ahu.cypher", GOOD)
    query = Catalog.load(tmp_path).get("zones_of_ahu")
    assert query.kind == "catalog"
    assert query.params == {"ahu": "AHU id"}
    assert query.statement.startswith("MATCH")


def test_match_statement_ignores_whitespace(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/q.cypher", GOOD)
    catalog = Catalog.load(tmp_path)
    reformatted = (
        "  MATCH (:AHU {id: $ahu})-[:FEEDS]->(:VAV)-[:SERVES]->(z:Zone)\n\nRETURN z.id AS zone LIMIT 100;"
    )
    assert catalog.match_statement(reformatted) is not None
    assert catalog.match_statement("MATCH (n) RETURN n LIMIT 1") is None


def test_missing_header_is_rejected(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/bad.cypher", "MATCH (n) RETURN n")
    with pytest.raises(CatalogError, match="header"):
        Catalog.load(tmp_path)


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/a.cypher", GOOD)
    _write(tmp_path, "rules/b.cypher", GOOD)
    with pytest.raises(CatalogError, match="duplicate"):
        Catalog.load(tmp_path)


def test_normalise() -> None:
    assert normalise("  MATCH (n)\n\tRETURN n ; ") == "MATCH (n) RETURN n"


TYPED = """// ---
// id: faults_of
// title: Faults of a building
// description: Faults by status.
// params:
//   building:
//     type: string?
//     example: QA-DOH-LH
//     description: Building id, or null for the site.
//   status:
//     type: string?
//     values: [open, resolved]
//     description: open, resolved, or null.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Most rows.
// ---
MATCH (f:Fault) WHERE $building IS NULL OR f.status = coalesce($status, f.status)
RETURN f.id AS fault LIMIT $limit
"""


def test_typed_parameters_parse_beside_their_descriptions(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/faults_of.cypher", TYPED)
    query = Catalog.load(tmp_path).get("faults_of")
    assert query.params == {
        "building": "Building id, or null for the site.",
        "status": "open, resolved, or null.",
        "limit": "Most rows.",
    }
    assert query.typed
    status, limit = query.types["status"], query.types["limit"]
    assert (status.type, status.nullable, status.kind, status.values) == (
        "string",
        True,
        "string?",
        ("open", "resolved"),
    )
    assert (limit.kind, limit.range) == ("int", (1.0, 500.0))
    assert query.types["building"].example == "QA-DOH-LH"
    assert limit.summary() == "an integer from 1 to 500"
    assert status.summary() == "one of 'open', 'resolved', or null"
    assert query.types["building"].summary() == "a string, or null (e.g. 'QA-DOH-LH')"


def test_a_description_only_header_is_untyped(tmp_path: Path) -> None:
    _write(tmp_path, "catalog/zones_of_ahu.cypher", GOOD)
    query = Catalog.load(tmp_path).get("zones_of_ahu")
    assert query.types == {} and not query.typed


@pytest.mark.parametrize(
    ("spec", "problem"),
    [
        ("type: integer", "has type 'integer'"),
        ("type: int\n//     range: 5", "has a range that is not [low, high]"),
        ("type: string\n//     range: [1, 2]", "has a range that is not [low, high]"),
        ("type: int\n//     maximum: 5", "has unknown keys ['maximum']"),
        ("type: int", "has no description"),
    ],
)
def test_a_malformed_typed_parameter_is_rejected(tmp_path: Path, spec: str, problem: str) -> None:
    described = "" if problem == "has no description" else "\n//     description: Most rows."
    text = GOOD.replace("//   ahu: AHU id", f"//   ahu:\n//     {spec}{described}")
    _write(tmp_path, "catalog/zones_of_ahu.cypher", text)
    with pytest.raises(CatalogError, match=re.escape(problem)):
        Catalog.load(tmp_path)


def test_statement_params_skips_strings_names_and_comments() -> None:
    statement = (
        "MATCH (n {id: $id}) // not $this\nWHERE n.x = '$not' AND n.`$no` = $limit RETURN n LIMIT $limit"
    )
    assert statement_params(statement) == {"id", "limit"}


def test_every_query_declares_exactly_the_parameters_its_cypher_uses() -> None:
    """Rules, checks and the catalogue. A command's parameters are its payload, which its ledger event
    also keeps, so a command may declare more than its statement reads."""
    mismatched = {
        q.id: sorted(set(q.params) ^ statement_params(q.statement))
        for q in Catalog.load(REPO / "queries")
        if q.kind != "commands" and set(q.params) != statement_params(q.statement)
    }
    assert mismatched == {}


_WEB_ENTRY = re.compile(r"^  (\w+): \{(.*)\},$", re.MULTILINE)
_WEB_KIND = re.compile(r'(\w+): "([\w?]+)"')


def test_declared_types_are_the_kinds_the_browser_checks() -> None:
    """The browser's catalogue types the same parameters the same way (web/src/relate/catalogue.ts)."""
    source = (REPO / "web" / "src" / "relate" / "catalogue.ts").read_text(encoding="utf-8")
    block = source[source.index("export const PARAMS = {") : source.index("} as const satisfies")]
    web = {m[1]: dict(_WEB_KIND.findall(m[2])) for m in _WEB_ENTRY.finditer(block)}
    typed = {q.id: {n: p.kind for n, p in q.types.items()} for q in Catalog.load(REPO / "queries") if q.types}
    assert typed, "no typed catalogue entry"
    assert {i: web.get(i) for i in typed} == typed


def test_repository_catalogue_is_valid() -> None:
    """Every committed query file parses and has a unique id."""
    root = REPO / "queries"
    if not root.exists():
        pytest.skip("no queries committed yet")
    Catalog.load(root)


# --- COLLECT subqueries and their inner LIMITs ------------------------------------------------------


def _blank_strings(statement: str) -> str:
    """The statement with its string literals blanked, so braces and keywords in them do not count."""
    return _STRING.sub(lambda m: " " * len(m.group()), statement)


def collect_subqueries(statement: str) -> list[tuple[int, int]]:
    """(opening brace, closing brace) of every ``COLLECT {}`` body, nested ones included."""
    text = _blank_strings(statement)
    closing: dict[int, int] = {}
    opened: list[int] = []
    for i, char in enumerate(text):
        if char == "{":
            opened.append(i)
        elif char == "}":
            closing[opened.pop()] = i
    return [(m.end() - 1, closing[m.end() - 1]) for m in _COLLECT.finditer(text)]


def own_limits(statement: str, body: tuple[int, int]) -> list[tuple[int, int]]:
    """Spans of the integer ``LIMIT`` clauses at the body's own level, outside any nested braces."""
    text = _blank_strings(statement)
    start, end = body
    depth, level = 0, dict[int, int]()
    for i in range(start + 1, end):
        level[i] = depth
        depth += {"{": 1, "}": -1}.get(text[i], 0)
    return [m.span() for m in _LIMIT.finditer(text, start + 1, end) if level[m.start()] == 0]


def without_inner_limits(statement: str, keep: frozenset[int] = frozenset()) -> str:
    """The statement with each ``COLLECT {}``'s own ``LIMIT`` removed, unless its value is in ``keep``.

    The outer ``LIMIT`` stays, and so does a kept one: a top-N the entry states (``the 20 latest``).
    """
    spans = sorted(
        (s for body in collect_subqueries(statement) for s in own_limits(statement, body)), reverse=True
    )
    for start, end in spans:
        if int(statement[start:end].rsplit(maxsplit=1)[-1]) not in keep:
            statement = statement[:start] + statement[end:]
    return statement


def test_the_walker_sees_nested_bodies_and_ignores_strings() -> None:
    statement = (
        "RETURN COLLECT { MATCH (z:Zone) RETURN {zone: z.id, rooms: COLLECT { MATCH (z)-->(r) "
        "RETURN r.id LIMIT 5 }} } AS zones, "
        "COLLECT { MATCH (n) WHERE n.note = 'LIMIT 3 }' RETURN n LIMIT 2 } AS ns LIMIT 1"
    )
    bodies = collect_subqueries(statement)
    assert [bool(own_limits(statement, body)) for body in bodies] == [False, True, True]
    stripped = without_inner_limits(statement)
    assert "LIMIT 5" not in stripped and "LIMIT 2" not in stripped
    assert "'LIMIT 3 }'" in stripped and stripped.endswith("LIMIT 1")
    assert "LIMIT 5" in without_inner_limits(statement, keep=frozenset({5}))


@pytest.fixture(scope="module")
def catalogue() -> Catalog:
    return Catalog.load(REPO / "queries")


def test_every_collect_subquery_has_its_own_limit(catalogue: Catalog) -> None:
    """Relate's --safe refuses a COLLECT {} without an inner LIMIT, even under an outer one."""
    unbounded = [
        f"{query.id} (statement line {query.statement.count(chr(10), 0, start) + 1})"
        for query in catalogue.of_kind("catalog")
        for start, end in collect_subqueries(query.statement)
        if not own_limits(query.statement, (start, end))
    ]
    assert not unbounded, f"COLLECT {{}} without an inner LIMIT: {unbounded}"


# --- The engine and the committed stores ------------------------------------------------------------


def test_engine_is_the_pinned_release() -> None:
    """pyproject, the CLI installer and the installed driver name the same Relate release."""
    dependencies = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "dependencies"
    ]
    installer = re.search(
        r'^VERSION="v(?P<v>[\d.]+)"$',
        (REPO / "scripts" / "install-relate.sh").read_text(encoding="utf-8"),
        re.M,
    )
    assert f"relate-db=={relate.__version__}" in dependencies
    assert installer is not None and installer["v"] == relate.__version__


@pytest.fixture(scope="module")
def stores() -> Iterator[dict[str, relate.Connection]]:
    """The committed bundles the catalogue reads, opened read-only (a writable open rewrites one)."""
    names = (CAMPUS, LBNL, FEDERATION, HOTEL, PORTFOLIO)
    missing = [name for name in names if not (STORES / f"{name}.rl").exists()]
    if missing:
        pytest.skip(f"committed stores not built: {missing}")
    connections = {name: relate.connect(str(STORES / f"{name}.rl"), read_only=True) for name in names}
    yield connections
    for connection in connections.values():
        connection.close()


def _store_of(query_id: str) -> str:
    if query_id.startswith("portfolio_"):
        return PORTFOLIO
    return FEDERATION if query_id.startswith("fl_") else CAMPUS


def test_every_entry_plans_on_the_pinned_engine(
    catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    """EXPLAIN compiles every entry without running it; 1.4 rejects shapes 1.2 accepted (fix A)."""
    failures: dict[str, str] = {}
    for query in catalogue.of_kind("catalog"):
        try:
            stores[_store_of(query.id)].execute("EXPLAIN " + query.statement).consume()
        except relate.Error as exc:
            failures[query.id] = str(exc)
    assert not failures


def _rows(db: relate.Connection, statement: str, params: dict[str, Any]) -> str:
    return json.dumps(
        [dict(r) for r in db.execute(statement, params).fetchall()], default=str, sort_keys=True
    )


_UNITS = "e:CoolingPlant OR e:ETS OR e:AHU OR e:VAV OR e:FCU OR e:Zone OR e:Room OR e:Building"
_DAY_TYPES = "['term', 'break', 'ramadan', 'saturday', 'closed']"
CASES: dict[str, tuple[tuple[str, ...], str]] = {
    "agent_affected": (
        (CAMPUS, HOTEL),
        "MATCH (e) WHERE e:CoolingPlant OR e:ETS OR e:AHU OR e:MAU OR e:OperatingSchedule "
        "RETURN {id: e.id, since: '2024-01-01', until: '2026-12-31', limit: 500} AS p",
    ),
    "agent_connection": (
        (CAMPUS, HOTEL),
        "MATCH (z:Zone) WITH z ORDER BY z.id LIMIT 5 MATCH (plant:CoolingPlant) "
        "UNWIND ['building', 'findings'] AS through "
        "RETURN {from: z.id, to: plant.id, through: through, groups: 2, limit: 100} AS p",
    ),
    "agent_equipment": ((CAMPUS, LBNL), f"MATCH (e) WHERE {_UNITS} RETURN {{id: e.id}} AS p"),
    "agent_ets_capacity": (
        (CAMPUS,),
        "MATCH (e:ETS) RETURN {ets: e.id, since: '2024-01-01', until: '2026-12-31'} AS p",
    ),
    "agent_fault_detail": ((CAMPUS, LBNL), "MATCH (f:Fault) RETURN {fault: f.id} AS p"),
    "agent_faults": (
        (CAMPUS, LBNL),
        "RETURN {building: null, rule: null, status: null, since: null, until: null, limit: 500} AS p",
    ),
    "agent_feedback_in_force": (
        (CAMPUS,),
        "MATCH (c:InboxItem) "
        "RETURN {subject: c.id, at: '2026-12-03T09:00:00+03:00', known_at: null, limit: 100} AS p",
    ),
    "agent_inbox": ((CAMPUS,), "MATCH (b:Building) RETURN {building: b.id, limit: 500} AS p"),
    "agent_memory_trail": ((CAMPUS,), "MATCH (c:InboxItem) RETURN {card: c.id, limit: 50} AS p"),
    "web_today_path": ((CAMPUS, HOTEL), "MATCH (c:InboxItem) RETURN {card: c.id} AS p"),
    "agent_judgment_trace": ((CAMPUS,), "MATCH (j:Judgment) RETURN {judgment: j.id} AS p"),
    "agent_ledger_accuracy": ((CAMPUS, HOTEL), "RETURN {model: null} AS p"),
    "agent_saving_days": (
        (CAMPUS,),
        f"MATCH (f:Fault)-[:ON]->(:AHU) RETURN {{fault: f.id, day_types: {_DAY_TYPES}}} AS p",
    ),
    "agent_saving_zone_inputs": ((CAMPUS,), "MATCH (f:Fault)-[:ON]->(:Zone) RETURN {fault: f.id} AS p"),
    "agent_schema_examples": ((CAMPUS, HOTEL), "RETURN {} AS p"),
    "agent_search": (
        (CAMPUS, HOTEL),
        "MATCH (e:SearchEntry) WITH e ORDER BY e.id LIMIT 1 "
        "UNWIND ['cooling', 'guest room 1108 fan coil', 'air handler on the weekend'] AS text "
        "RETURN {text: text, vector: toFloatList(e.embedding), "
        "kinds: ['card', 'equipment', 'finding', 'note', 'room', 'rule'], limit: 50} AS p",
    ),
    "agent_zone_occupancy": ((CAMPUS,), "MATCH (b:Building) RETURN {building: b.id, limit: 500} AS p"),
    "fdd_blast_radius": ((CAMPUS, LBNL), "RETURN {building: null, rules: null, limit: 500} AS p"),
    "fdd_fault_context": ((CAMPUS, LBNL), "MATCH (f:Fault) RETURN {fault: f.id} AS p"),
    "fdd_fault_search": (
        (CAMPUS, LBNL),
        "RETURN {text: 'zone OR ahu OR cold OR warm OR schedule OR valve', building: null, status: null, "
        "limit: 500} AS p",
    ),
    "fdd_open_faults": ((CAMPUS, LBNL), "RETURN {building: null, min_severity: null, limit: 500} AS p"),
    "fdd_room_findings": (
        (HOTEL,),
        "RETURN {card: null, limit: 5000} AS p UNION ALL "
        "MATCH (c:InboxItem) RETURN {card: c.id, limit: 5000} AS p",
    ),
    "fdd_shared_cause": (
        (HOTEL, CAMPUS),
        "MATCH (r:Rule)<-[:DETECTED_BY]-(f:Finding)-[:ON]->(:Zone) "
        "WITH r, collect(f.id) AS ids RETURN {findings: ids, scope: null, limit: 1000} AS p",
    ),
    "fl_contamination": ((FEDERATION,), "MATCH (c:Client) RETURN {client: c.id, round: 1} AS p"),
    "fl_model_lineage": (
        (FEDERATION,),
        "MATCH (m:ModelVersion) WHERE NOT EXISTS { (:ModelVersion)-[:DERIVED_FROM]->(m) } "
        "RETURN {model: m.id} AS p",
    ),
    "mv_outcomes": ((CAMPUS,), "RETURN {limit: 500} AS p"),
    "portfolio_energy_by_month": (
        (PORTFOLIO,),
        "MATCH (b:Building) "
        "RETURN {building: b.id, since: '2024-01-01', until: '2026-12-31', limit: 500} AS p",
    ),
    "portfolio_outcomes": ((PORTFOLIO,), "RETURN {limit: 500} AS p"),
    "portfolio_repeat_causes": ((PORTFOLIO,), "RETURN {min_sites: 1, limit: 500} AS p"),
    "portfolio_rule_waste": ((PORTFOLIO,), "RETURN {limit: 500} AS p"),
    "portfolio_sites": ((PORTFOLIO,), "RETURN {} AS p"),
    "mv_unverified_interventions": ((CAMPUS,), "RETURN {limit: 500} AS p"),
    "web_today_outcome": ((CAMPUS, HOTEL), "MATCH (c:InboxItem) RETURN {card: c.id} AS p"),
}
"""For every entry with a COLLECT {}: the stores and a statement listing its parameter sets, one per
entity where the entry takes one (for a lineage, every leaf: its walk covers every ancestor), else
the widest single call."""
TOP_N = {
    "fdd_fault_context": frozenset({20}),
    "agent_affected": frozenset({20}),
    "agent_search": frozenset({3, 50}),
    "portfolio_sites": frozenset({12}),
}
"""Inner limits that are a top-N the entry states in its returns, not a safety bound."""


def test_every_bounded_entry_has_store_cases(catalogue: Catalog) -> None:
    bounded = {q.id for q in catalogue.of_kind("catalog") if collect_subqueries(q.statement)}
    assert bounded == set(CASES)


@pytest.mark.parametrize("query_id", sorted(CASES))
def test_inner_limits_cut_nothing_in_the_committed_stores(
    query_id: str, catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    """The bounded entry returns exactly the rows of its unbounded text, for every case."""
    statement = catalogue.get(query_id).statement
    unbounded = without_inner_limits(statement, keep=TOP_N.get(query_id, frozenset()))
    assert unbounded != statement
    names, cases = CASES[query_id]
    checked = 0
    for name in names:
        db = stores[name]
        for case in db.execute(cases).fetchall():
            params = dict(case["p"])
            assert _rows(db, statement, params) == _rows(db, unbounded, params), f"{name}: {params}"
            checked += 1
    assert checked, f"no parameter sets for {query_id}"


# --- Fixes A and B ----------------------------------------------------------------------------------

_DOWNSTREAM = """
MATCH (e {id: $id})-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES*1..4]->(z:Zone)
WITH DISTINCT z
OPTIONAL MATCH (z)-[:HAS_ROOM]->(r:Room)
WITH z, r ORDER BY r.id
WITH z, collect(r.id) AS rooms ORDER BY z.id
RETURN collect({zone: z.id, rooms: rooms}) AS zones
"""


def test_agent_equipment_lists_each_downstream_zone_once_in_order(
    catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    """Fix A: 1.4 rejects ``RETURN DISTINCT {...} ORDER BY z.id``; ``WITH DISTINCT z ORDER BY z.id`` keeps
    the answer: each zone below a unit once, by id, with its rooms by id."""
    statement = catalogue.get("agent_equipment").statement
    db = stores[CAMPUS]
    units = db.execute(
        "MATCH (e) WHERE e:CoolingPlant OR e:ETS OR e:AHU OR e:VAV OR e:FCU RETURN e.id AS id ORDER BY id"
    ).fetchall()
    widest = 0
    for unit in units:
        zones = db.execute(statement, {"id": unit["id"]}).fetchall()[0]["downstream_zones"]
        assert zones == db.execute(_DOWNSTREAM, {"id": unit["id"]}).fetchall()[0]["zones"], unit["id"]
        widest = max(widest, len(zones))
    assert widest == db.execute("MATCH (z:Zone) RETURN count(z) AS n").fetchall()[0]["n"]


TIE = (1382.7, 897.5, 876.6, 244.6)
"""Four days of the Administration building in Ramadan 2025, the four days behind one row of
recorded session s5. Their mean, 850.35, is a rounding tie: on Relate 1.4 a float ``avg`` gives
850.3 for 8 of the 24 orders the days can be read in and 850.4 for the rest."""

_DAYS = """
CREATE (:Building {id: 'B'})<-[:METERS]-(m:Meter {id: 'M', kind: 'chilledwater'})
WITH m UNWIND range(0, size($kwh) - 1) AS i
CREATE (m)-[:HAS_DAY]->(:DayProfile {day: date('2025-03-02') + duration({days: 7 * i}), day_type: 'ramadan',
                                     dow: 7, kwh: $kwh[i]})
"""


def test_energy_by_day_type_does_not_depend_on_the_order_days_are_read(catalogue: Catalog) -> None:
    """Fix B: integer watt-hours, divided once, give the exact decimal answer in every order."""
    statement = catalogue.get("agent_energy_by_day_type").statement
    total = sum(Decimal(str(kwh)) for kwh in TIE)
    exact = (float((total / len(TIE)).quantize(Decimal("0.1"), ROUND_HALF_UP)), float(total))
    answers: set[tuple[float, float]] = set()
    for order in itertools.permutations(TIE):
        db = relate.connect(":memory:")
        try:
            db.execute(_DAYS, {"kwh": list(order)}).fetchall()
            row = db.execute(
                statement, {"building": "B", "since": "2025-03-01", "until": "2025-03-31"}
            ).fetchall()[0]
            answers.add((row["mean_kwh"], row["total_kwh"]))
        finally:
            db.close()
    assert answers == {exact} == {(850.4, 3401.4)}
