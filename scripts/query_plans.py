"""Write the query plan table: how Relate runs every catalogue query on the committed stores.

Each catalogue query runs once under ``PROFILE`` on a read-only copy of each site's store, the
campus and the hotel (the federated-learning queries on the stores they read: the federation
and one client building). From the plan Relate returns (``ResultSummary.plan``) it records the
operators that read the store first, the db hits summed over every operator, and the rows; the
plain statement is then timed, and its median kept. Db hits and rows are deterministic for a
given store and statement, so ``tests/perf/test_query_plans.py`` checks the committed table
against a fresh run and holds every query under its ceiling (``tests/perf/db_hit_ceilings.toml``);
milliseconds depend on the machine and are reported, never compared.

The parameters come from each store itself (``CASES``): the first unit by id, the last week of
daily profiles, the week from the hotel's first departure, and so on. The speed test
(``tests/perf/test_perf_catalogue.py``) times the same calls.

Writes ``reports/relate/query-plans.json`` and ``reports/relate/query-plans.md``.

Usage: uv run python scripts/query_plans.py [--check]
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple

import relate

from barid.catalog import Catalog, Query

REPO = Path(__file__).resolve().parents[1]
STORES = REPO / "stores"
REPORT = REPO / "reports" / "relate"
JSON_OUT, MD_OUT = REPORT / "query-plans.json", REPORT / "query-plans.md"

CAMPUS, HOTEL, FEDERATION, CLIENT, PORTFOLIO = "campus", "hotel", "federation", "client", "portfolio"
SITES: dict[str, str] = {
    CAMPUS: "qa-doh-campus",
    HOTEL: "qa-doh-hotel",
    FEDERATION: "federation",
    CLIENT: "bdg2-panther",
    PORTFOLIO: "qa-doh-portfolio",
}
"""Each site and the committed store (``stores/<name>.rl``) it is read from."""
WARMUP, RUNS = 2, 9

_DAY_TYPES = "['term', 'break', 'ramadan', 'saturday', 'closed']"
_WINDOW = "since: '2025-01-01', until: '2026-12-31'"
_BUILDING = (
    "MATCH (b:Building)<-[:METERS]-(:Meter {kind: 'chilledwater'}) WITH DISTINCT b ORDER BY b.id LIMIT 1 "
)
"""The first building, by id, with a chilled-water meter."""
_FAULT = "MATCH (f:Fault) WITH f ORDER BY f.id LIMIT 1 "
_CARD = "MATCH (c:InboxItem) WITH c ORDER BY c.rank, c.id LIMIT 1 "
_STAY_WEEK = (
    "MATCH (s:RoomStay) WITH min(s.depart) AS d "
    "WITH toString(d) AS since, toString(d + duration({days: 6})) AS until "
)
"""The week from the first departure of a stay in the hotel store, whichever week that is."""
_LAST_WEEK = (
    "CALL () { MATCH (d:DayProfile) RETURN max(d.day) AS last } "
    "WITH *, toString(last - duration({days: 6})) AS since, toString(last) AS until "
)
"""The last week the store has days for, beside what the statement matched before it."""
_AHU = "MATCH (e:AHU) WITH e ORDER BY e.id LIMIT 1 "
_BUILDING_LAST_WEEK = (
    f"{_BUILDING}{_LAST_WEEK}RETURN {{space: b.id, since: since, until: until, limit: 5000}} AS p"
)

CASES: dict[str, str | dict[str, str]] = {
    "agent_affected": {
        CAMPUS: f"{_AHU}{_LAST_WEEK}RETURN {{id: e.id, since: since, until: until, limit: 500}} AS p",
        HOTEL: f"{_STAY_WEEK}MATCH (u:MAU) WITH since, until, u ORDER BY u.id LIMIT 1 "
        "RETURN {id: u.id, since: since, until: until, limit: 500} AS p",
    },
    "agent_calendar": f"RETURN {{{_WINDOW}}} AS p",
    "agent_campus_overview": "RETURN {limit: 50} AS p",
    "agent_connection": (
        "MATCH (f:Fault)-[:SYMPTOM_IN]->(z:Zone) WITH z ORDER BY z.id LIMIT 1 "
        "MATCH (plant:CoolingPlant) WITH z, plant ORDER BY plant.id LIMIT 1 "
        "RETURN {from: z.id, to: plant.id, through: null, groups: 2, limit: 20} AS p"
    ),
    "agent_daily_energy": f"{_BUILDING}RETURN {{building: b.id, {_WINDOW}, limit: 400}} AS p",
    "agent_energy_by_day_type": f"{_BUILDING}RETURN {{building: b.id, {_WINDOW}}} AS p",
    "agent_entity_lookup": "MATCH (e:AHU) WITH e ORDER BY e.id LIMIT 10 RETURN {ids: collect(e.id)} AS p",
    "agent_equipment": f"{_AHU}RETURN {{id: e.id}} AS p",
    "agent_ets_capacity": f"MATCH (e:ETS) WITH e ORDER BY e.id LIMIT 1 RETURN {{ets: e.id, {_WINDOW}}} AS p",
    "agent_expected_use": {
        CAMPUS: _BUILDING_LAST_WEEK,
        HOTEL: f"{_STAY_WEEK}RETURN {{space: 'HTL-L12', since: since, until: until, limit: 5000}} AS p",
    },
    "agent_fault_detail": f"{_FAULT}RETURN {{fault: f.id}} AS p",
    "agent_fault_severity": "MATCH (f:Fault) WITH f ORDER BY f.id LIMIT 20 RETURN {ids: collect(f.id)} AS p",
    "agent_faults": (
        "RETURN {building: null, rule: null, status: null, since: null, until: null, limit: 500} AS p"
    ),
    "agent_feedback_in_force": (
        "RETURN {subject: null, at: '2026-12-03T09:00:00+03:00', known_at: null, limit: 500} AS p"
    ),
    "agent_hourly_profile": f"{_BUILDING}RETURN {{building: b.id, {_WINDOW}, day_type: null}} AS p",
    "agent_inbox": "RETURN {building: null, limit: 500} AS p",
    "agent_judgment_trace": (
        "OPTIONAL MATCH (j:Judgment) WITH j ORDER BY j.id LIMIT 1 "
        "RETURN {judgment: coalesce(j.id, 'no-judgment')} AS p"
    ),
    "agent_ledger_accuracy": "RETURN {model: null} AS p",
    "agent_memory_trail": (
        "MATCH (c:InboxItem) WITH c ORDER BY size(coalesce(c.note_ids, [])) DESC, c.rank, c.id LIMIT 1 "
        "RETURN {card: c.id, limit: 50} AS p"
    ),
    "agent_meter_subtree": (
        "MATCH (m:Meter) WITH m ORDER BY m.id LIMIT 1 RETURN {meter: m.id, limit: 500} AS p"
    ),
    "agent_observability": "MATCH (e:AHU) WITH e ORDER BY e.id LIMIT 10 RETURN {ids: collect(e.id)} AS p",
    "agent_outcome_lookup": (
        "OPTIONAL MATCH (i:Intervention) WITH i ORDER BY i.id LIMIT 10 RETURN {ids: collect(i.id)} AS p"
    ),
    "agent_room_stays": {
        CAMPUS: _BUILDING_LAST_WEEK,
        HOTEL: f"{_STAY_WEEK}MATCH (b:Building {{use_type: 'hotel'}}) "
        "RETURN {space: b.id, since: since, until: until, limit: 5000} AS p",
    },
    "agent_saving_days": (
        "MATCH (f:Fault)-[:SYMPTOM_IN]->(:Zone) WITH DISTINCT f ORDER BY f.id LIMIT 1 "
        f"RETURN {{fault: f.id, day_types: {_DAY_TYPES}}} AS p"
    ),
    "agent_saving_zone_inputs": (
        "MATCH (f:Fault)-[:ON]->(:Zone) WITH f ORDER BY f.id LIMIT 1 RETURN {fault: f.id} AS p"
    ),
    "agent_schema_examples": "RETURN {} AS p",
    "agent_search": (
        "MATCH (e:SearchEntry {kind: 'equipment'}) WITH e ORDER BY e.id LIMIT 1 "
        "RETURN {text: 'air handling unit cooling', vector: toFloatList(e.embedding), "
        "kinds: ['card', 'equipment', 'finding', 'note', 'room', 'rule'], limit: 10} AS p"
    ),
    "agent_similar_days": ("MATCH (d:DayProfile) WITH d ORDER BY d.id LIMIT 1 RETURN {day: d.id, k: 5} AS p"),
    "agent_store_horizon": "RETURN {} AS p",
    "agent_stream_health": f"{_AHU}RETURN {{id: e.id, limit: 500}} AS p",
    "agent_whatif_preview": (
        "MATCH (:TwinPreview)-[:PREVIEWS]->(t:InboxItem) WITH t ORDER BY t.id LIMIT 1 "
        "RETURN {id: t.id, limit: 500} AS p"
    ),
    "agent_zone_occupancy": f"{_BUILDING}RETURN {{building: b.id, limit: 500}} AS p",
    "fdd_blast_radius": "RETURN {building: null, rules: null, limit: 500} AS p",
    "fdd_fault_context": f"{_FAULT}RETURN {{fault: f.id}} AS p",
    "fdd_fault_search": (
        "RETURN {text: 'zone OR ahu OR cold OR warm OR schedule OR valve OR room', building: null, "
        "status: 'open', limit: 20} AS p"
    ),
    "fdd_open_faults": "RETURN {building: null, min_severity: null, limit: 500} AS p",
    "fdd_room_findings": "RETURN {card: null, limit: 5000} AS p",
    "fdd_shared_cause": (
        "MATCH (r:Rule)<-[:DETECTED_BY]-(f:Finding)-[:ON]->(:Zone) "
        "WITH r, collect(f.id) AS ids ORDER BY size(ids) DESC, r.id LIMIT 1 "
        "RETURN {findings: ids, scope: null, limit: 1000} AS p"
    ),
    "fl_client_signature": (
        "RETURN {use_groups: ['Education', 'Office', 'Lodging/residential', "
        "'Entertainment/public assembly', 'Public services', 'Other']} AS p"
    ),
    "fl_contamination": (
        "MATCH (c:Client) WITH c ORDER BY c.id LIMIT 1 RETURN {client: c.id, round: 1} AS p"
    ),
    "fl_model_lineage": (
        "MATCH (m:ModelVersion) WHERE NOT EXISTS { (:ModelVersion)-[:DERIVED_FROM]->(m) } "
        "WITH m ORDER BY m.id LIMIT 1 RETURN {model: m.id} AS p"
    ),
    "fl_similar_clients": (
        "MATCH (c:Client) WHERE c.signature IS NOT NULL WITH c ORDER BY c.id LIMIT 1 "
        "RETURN {signature: c.signature, k: 3} AS p"
    ),
    "mv_anomalies": "RETURN {meter: null, since: null, until: null, limit: 500} AS p",
    "portfolio_energy_by_month": (
        "RETURN {building: null, since: '2024-01-01', until: '2026-12-31', limit: 500} AS p"
    ),
    "portfolio_outcomes": "RETURN {limit: 500} AS p",
    "portfolio_repeat_causes": "RETURN {min_sites: 1, limit: 500} AS p",
    "portfolio_rule_waste": "RETURN {limit: 500} AS p",
    "portfolio_sites": "RETURN {} AS p",
    "mv_outcomes": "RETURN {limit: 500} AS p",
    "mv_unverified_interventions": "RETURN {limit: 500} AS p",
    "web_audit_events": "RETURN {limit: 500} AS p",
    "web_card_notices": f"{_CARD}RETURN {{card: c.id}} AS p",
    "web_day_shapes": (
        "MATCH (d:DayProfile) WITH d ORDER BY d.day DESC, d.id LIMIT 50 RETURN {days: collect(d.id)} AS p"
    ),
    "web_explore_campus": "RETURN {} AS p",
    "web_explore_faults": "RETURN {} AS p",
    "web_explore_rules": "RETURN {} AS p",
    "web_live_state": "MATCH (s:Site) WITH s ORDER BY s.id LIMIT 1 RETURN {site: s.id} AS p",
    "web_savings_outcomes": "RETURN {limit: 50} AS p",
    "web_savings_waiting": "RETURN {limit: 50} AS p",
    "web_today_context": "RETURN {limit: 500} AS p",
    "web_today_outcome": f"{_CARD}RETURN {{card: c.id}} AS p",
    "web_today_path": f"{_CARD}RETURN {{card: c.id}} AS p",
}
"""For each catalogue query, a statement returning its parameters as one map ``p``: one for every
site it runs on, or one per site where the sites differ (a hotel's stays, a campus's timetable)."""


def reads_its_own_store(query_id: str) -> bool:
    """Whether a query reads a store of its own (the federation's, the portfolio's), not a site's."""
    return query_id.startswith(("fl_", "portfolio_"))


def sites_of(query_id: str) -> tuple[str, ...]:
    """The stores a query is profiled and timed on: both buildings, or the one store it is written for."""
    if query_id == "fl_client_signature":
        return (CLIENT,)
    if query_id.startswith("fl_"):
        return (FEDERATION,)
    if query_id.startswith("portfolio_"):
        return (PORTFOLIO,)
    return (CAMPUS, HOTEL)


def case(query_id: str, site: str) -> str:
    """The statement deriving ``query_id``'s parameters on ``site``."""
    derive = CASES[query_id]
    return derive if isinstance(derive, str) else derive[site]


@contextmanager
def open_sites() -> Iterator[dict[str, relate.Connection]]:
    """Every site's committed store, copied to a scratch folder and opened read-only."""
    missing = [name for name in SITES.values() if not (STORES / f"{name}.rl").exists()]
    if missing:
        raise FileNotFoundError(f"committed stores not built: {missing}")
    with tempfile.TemporaryDirectory(prefix="barid-plans-") as scratch:
        opened: dict[str, relate.Connection] = {}
        try:
            for site, name in SITES.items():
                copy = Path(scratch) / f"{name}.rl"
                shutil.copyfile(STORES / f"{name}.rl", copy)
                opened[site] = relate.connect(str(copy), read_only=True)
            yield opened
        finally:
            for db in opened.values():
                db.close()


def params_for(db: relate.Connection, query_id: str, site: str) -> dict[str, Any]:
    found = db.execute(case(query_id, site)).fetchall()
    if not found:
        raise LookupError(f"{query_id}: no parameters on the {site} store")
    params = dict(found[0]["p"])
    return {k: list(v.values) if isinstance(v, relate.Vector) else v for k, v in params.items()}


def _operators(node: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    yield node
    for child in node.get("children") or []:
        yield from _operators(child)


def _measured(node: Mapping[str, Any]) -> bool:
    """False for an operator fused into its parent, which carries its work."""
    return node.get("actual") is not None and node["actual"].get("rows") is not None


def db_hits(plan: Mapping[str, Any]) -> int:
    """Db hits summed over every operator of a profiled plan (subquery bodies are counted by their parent)."""
    return sum(int(op["actual"].get("db_hits") or 0) for op in _operators(plan["root"]) if _measured(op))


def leading(plan: Mapping[str, Any]) -> list[str]:
    """The operators that read the store first: each leaf of the plan, then the two operators above it."""
    chains: list[list[str]] = []

    def walk(node: Mapping[str, Any], above: list[str]) -> None:
        children = [c for c in node.get("children") or [] if _measured(c)]
        here = [str(node["operator"]), *above]
        if not children:
            chains.append(here[:3])
        for child in children:
            walk(child, here)

    walk(plan["root"], [])
    return [" > ".join(chain) for chain in chains]


class Measure(NamedTuple):
    db_hits: int
    rows: int
    operators: list[str]
    ms: float

    def stable(self) -> dict[str, Any]:
        """What a fresh run must reproduce: everything but the time."""
        return {"db_hits": self.db_hits, "rows": self.rows, "operators": self.operators}


def profile(db: relate.Connection, query: Query, params: Mapping[str, Any]) -> tuple[Measure, dict[str, Any]]:
    """One ``PROFILE`` run for the plan, then the median time of the plain statement."""
    result = db.execute("PROFILE " + query.statement, dict(params))
    rows = len(result.fetchall())
    plan: dict[str, Any] = result.consume().plan
    for _ in range(WARMUP):
        db.execute(query.statement, dict(params)).fetchall()
    times: list[float] = []
    for _ in range(RUNS):
        started = time.perf_counter()
        db.execute(query.statement, dict(params)).fetchall()
        times.append((time.perf_counter() - started) * 1000)
    measure = Measure(db_hits(plan), rows, leading(plan), round(statistics.median(times), 1))
    return measure, plan


def measure_all(*, timed: bool = True) -> dict[str, dict[str, Measure]]:
    """Every catalogue query on each of its sites."""
    catalogue = Catalog.load(REPO / "queries")
    measures: dict[str, dict[str, Measure]] = {}
    with open_sites() as dbs:
        for query in sorted(catalogue.of_kind("catalog"), key=lambda q: q.id):
            measures[query.id] = {}
            for site in sites_of(query.id):
                db = dbs[site]
                params = params_for(db, query.id, site)
                if timed:
                    measure, _ = profile(db, query, params)
                else:
                    result = db.execute("PROFILE " + query.statement, params)
                    rows = len(result.fetchall())
                    plan = result.consume().plan
                    measure = Measure(db_hits(plan), rows, leading(plan), 0.0)
                measures[query.id][site] = measure
    return measures


def expectation(measures: dict[str, dict[str, Measure]] | None = None) -> dict[str, Any]:
    """The table's JSON without times: what ``tests/perf/test_query_plans.py`` compares."""
    measures = measures if measures is not None else measure_all(timed=False)
    return {qid: {site: m.stable() for site, m in by_site.items()} for qid, by_site in measures.items()}


def _document(measures: dict[str, dict[str, Measure]]) -> dict[str, Any]:
    catalogue = Catalog.load(REPO / "queries")
    return {
        "relate": relate.__version__,
        "stores": {site: f"stores/{name}.rl" for site, name in SITES.items()},
        "runs": {"warmup": WARMUP, "timed": RUNS},
        "queries": [
            {
                "id": qid,
                "title": catalogue.get(qid).title,
                "sites": {site: {**m.stable(), "ms": m.ms} for site, m in by_site.items()},
            }
            for qid, by_site in measures.items()
        ],
    }


def _cell(measure: Measure | None) -> tuple[str, str, str]:
    if measure is None:
        return ("", "", "")
    return (f"{measure.db_hits:,}", f"{measure.rows:,}", f"{measure.ms:.1f}")


def _markdown(measures: dict[str, dict[str, Measure]]) -> str:
    catalogue = Catalog.load(REPO / "queries")
    lines = [
        "# How Relate runs each catalogue query",
        "",
        "Every query in `queries/catalog`, profiled with `PROFILE` on read-only copies of the committed "
        f"stores (Relate {relate.__version__}). **Db hits** are summed over every operator of the plan "
        "Relate returns (`ResultSummary.plan`), subqueries included; with **rows** they are deterministic "
        "for a store and a statement, and `tests/perf/test_query_plans.py` checks this table against a "
        "fresh run and holds each query under its ceiling in `tests/perf/db_hit_ceilings.toml`. **ms** is "
        f"the median of {RUNS} runs after {WARMUP} warm-up runs on the machine that wrote the table: "
        "indicative only. **Leading operators** are where the plan reads the store first, leaf first.",
        "",
        "Regenerate with `uv run python scripts/query_plans.py` after a change to a query or a store; "
        "`--check` compares without writing.",
        "",
        "## Campus and hotel",
        "",
        "| Query | What it is for | Leading operators "
        "| Campus db hits | rows | ms | Hotel db hits | rows | ms |",
        "|---|---|---|--:|--:|--:|--:|--:|--:|",
    ]
    federated: list[str] = []
    portfolio: list[str] = []
    for qid, by_site in measures.items():
        title = catalogue.get(qid).title.replace("|", "\\|")
        ops = "<br>".join(f"`{o}`" for o in dict.fromkeys(op for m in by_site.values() for op in m.operators))
        if reads_its_own_store(qid):
            rows = federated if qid.startswith("fl_") else portfolio
            for site, m in by_site.items():
                rows.append(
                    f"| `{qid}` | {title} | {ops} | {site} | {m.db_hits:,} | {m.rows:,} | {m.ms:.1f} |"
                )
            continue
        campus, hotel = _cell(by_site.get(CAMPUS)), _cell(by_site.get(HOTEL))
        lines.append(f"| `{qid}` | {title} | {ops} | {' | '.join(campus)} | {' | '.join(hotel)} |")
    lines += [
        "",
        "## Federated learning",
        "",
        "These read the federation's store and one client building's store, not a site's.",
        "",
        "| Query | What it is for | Leading operators | Store | Db hits | rows | ms |",
        "|---|---|---|---|--:|--:|--:|",
        *federated,
        "",
        "## Portfolio",
        "",
        "These read the portfolio store: both sites added up per building, nothing below building level.",
        "",
        "| Query | What it is for | Leading operators | Store | Db hits | rows | ms |",
        "|---|---|---|---|--:|--:|--:|",
        *portfolio,
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="compare with the committed table, write nothing"
    )
    args = parser.parse_args()
    if args.check:
        committed = json.loads(JSON_OUT.read_text("utf-8"))
        written = {
            q["id"]: {s: {k: v for k, v in m.items() if k != "ms"} for s, m in q["sites"].items()}
            for q in committed["queries"]
        }
        fresh = expectation()
        stale = sorted(q for q in fresh.keys() | written.keys() if fresh.get(q) != written.get(q))
        if stale:
            print(f"query plans changed: {stale}; run scripts/query_plans.py", file=sys.stderr)
            return 1
        return 0
    measures = measure_all()
    REPORT.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_text(json.dumps(_document(measures), indent=2, ensure_ascii=False) + "\n", "utf-8")
    MD_OUT.write_text(_markdown(measures), "utf-8")
    print(f"wrote {JSON_OUT.relative_to(REPO)} and {MD_OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
