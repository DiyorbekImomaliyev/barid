"""Every catalogue query stays inside its time budget on the committed stores.

Budget (ADR 0023 and the build checklist): median at most 100 ms and p95 at most 150 ms per
query, measured by the ``QueryTrace`` that ``barid.store.run`` emits, on a store opened
read-only after two warm-up runs. A new catalogue entry must add its parameters below, so no
query escapes the budget.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid import obs
from barid.catalog import Catalog, Query
from barid.store import run

REPO = Path(__file__).resolve().parents[2]
STORES = REPO / "stores"
CAMPUS, FEDERATION, CLIENT = "qa-doh-campus", "federation", "bdg2-panther"
HOTEL, PORTFOLIO = "qa-doh-hotel", "qa-doh-portfolio"
MEDIAN_MS, P95_MS = 100.0, 150.0
WARMUP, RUNS, ATTEMPTS = 2, 20, 2

_DAY_TYPES = "['term', 'break', 'ramadan', 'saturday', 'closed']"
_WINDOW = "since: '2025-01-01', until: '2026-12-31'"
_BUILDING = "MATCH (b:Building) WITH b ORDER BY b.id LIMIT 1 "
_FAULT = "MATCH (f:Fault) WITH f ORDER BY f.id LIMIT 1 "
_STAY_WEEK = (
    "MATCH (s:RoomStay) WITH min(s.depart) AS d "
    "WITH toString(d) AS since, toString(d + duration({days: 6})) AS until "
)
"""The first week every stay the hotel store holds is inside, whichever weeks those are."""
_CARD = "MATCH (c:InboxItem) WITH c ORDER BY c.rank, c.id LIMIT 1 "
PARAMS: dict[str, tuple[str, str]] = {
    "agent_affected": (
        HOTEL,
        f"{_STAY_WEEK} MATCH (u:MAU) WITH since, until, u ORDER BY u.id LIMIT 1 "
        "RETURN {id: u.id, since: since, until: until, limit: 500} AS p",
    ),
    "agent_calendar": (CAMPUS, f"RETURN {{{_WINDOW}}} AS p"),
    "agent_campus_overview": (CAMPUS, "RETURN {limit: 50} AS p"),
    "agent_connection": (
        HOTEL,
        "MATCH (f:Fault)-[:SYMPTOM_IN]->(z:Zone) WITH z ORDER BY z.id LIMIT 1 "
        "MATCH (plant:CoolingPlant) RETURN {from: z.id, to: plant.id, groups: 2, limit: 20} AS p",
    ),
    "agent_daily_energy": (CAMPUS, f"{_BUILDING} RETURN {{building: b.id, {_WINDOW}, limit: 400}} AS p"),
    "agent_energy_by_day_type": (CAMPUS, f"{_BUILDING} RETURN {{building: b.id, {_WINDOW}}} AS p"),
    "agent_entity_lookup": (CAMPUS, "MATCH (e:AHU) WITH e LIMIT 10 RETURN {ids: collect(e.id)} AS p"),
    "agent_equipment": (CAMPUS, "MATCH (e:AHU) WITH e ORDER BY e.id LIMIT 1 RETURN {id: e.id} AS p"),
    "agent_ets_capacity": (CAMPUS, f"MATCH (e:ETS) WITH e LIMIT 1 RETURN {{ets: e.id, {_WINDOW}}} AS p"),
    "agent_fault_detail": (CAMPUS, f"{_FAULT} RETURN {{fault: f.id}} AS p"),
    "agent_fault_severity": (CAMPUS, "MATCH (f:Fault) WITH f LIMIT 20 RETURN {ids: collect(f.id)} AS p"),
    "agent_expected_use": (
        HOTEL,
        f"{_STAY_WEEK} RETURN {{space: 'HTL-L12', since: since, until: until, limit: 5000}} AS p",
    ),
    "agent_faults": (
        CAMPUS,
        "RETURN {building: null, rule: null, status: null, since: null, until: null, limit: 500} AS p",
    ),
    "agent_feedback_in_force": (
        CAMPUS,
        "RETURN {subject: null, at: '2026-12-03T09:00:00+03:00', known_at: null, limit: 500} AS p",
    ),
    "agent_inbox": (CAMPUS, "RETURN {building: null, limit: 500} AS p"),
    "agent_hourly_profile": (
        CAMPUS,
        f"{_BUILDING} RETURN {{building: b.id, {_WINDOW}, day_type: null}} AS p",
    ),
    "agent_judgment_trace": (CAMPUS, "MATCH (j:Judgment) WITH j LIMIT 1 RETURN {judgment: j.id} AS p"),
    "agent_ledger_accuracy": (CAMPUS, "RETURN {model: null} AS p"),
    "agent_meter_subtree": (
        CAMPUS,
        "MATCH (m:Meter) WITH m ORDER BY m.id LIMIT 1 RETURN {meter: m.id, limit: 500} AS p",
    ),
    "agent_observability": (CAMPUS, "MATCH (e:AHU) WITH e LIMIT 10 RETURN {ids: collect(e.id)} AS p"),
    "agent_outcome_lookup": (
        CAMPUS,
        "MATCH (i:Intervention) WITH i LIMIT 10 RETURN {ids: collect(i.id)} AS p",
    ),
    "agent_room_stays": (
        HOTEL,
        f"{_STAY_WEEK} MATCH (b:Building {{use_type: 'hotel'}}) "
        "RETURN {space: b.id, since: since, until: until, limit: 5000} AS p",
    ),
    "agent_saving_days": (
        CAMPUS,
        f"MATCH (f:Fault)-[:ON]->(:AHU) WITH f LIMIT 1 RETURN {{fault: f.id, day_types: {_DAY_TYPES}}} AS p",
    ),
    "agent_saving_zone_inputs": (
        CAMPUS,
        "MATCH (f:Fault)-[:ON]->(:Zone) WITH f LIMIT 1 RETURN {fault: f.id} AS p",
    ),
    "agent_schema_examples": (HOTEL, "RETURN {} AS p"),
    "agent_search_corpus": (HOTEL, "RETURN {} AS p"),
    "agent_similar_days": (CAMPUS, "MATCH (d:DayProfile) WITH d LIMIT 1 RETURN {day: d.id, k: 5} AS p"),
    "agent_store_horizon": (CAMPUS, "RETURN {} AS p"),
    "agent_stream_health": (
        CAMPUS,
        "MATCH (e:AHU) WITH e ORDER BY e.id LIMIT 1 RETURN {id: e.id, limit: 500} AS p",
    ),
    "agent_zone_occupancy": (CAMPUS, f"{_BUILDING} RETURN {{building: b.id, limit: 500}} AS p"),
    "fdd_blast_radius": (CAMPUS, "RETURN {building: null, rules: null, limit: 500} AS p"),
    "fdd_fault_context": (CAMPUS, f"{_FAULT} RETURN {{fault: f.id}} AS p"),
    "fdd_fault_search": (
        CAMPUS,
        "RETURN {text: 'zone OR ahu OR cold OR warm OR schedule OR valve', building: null, status: null, "
        "limit: 20} AS p",
    ),
    "fdd_open_faults": (CAMPUS, "RETURN {building: null, min_severity: null, limit: 500} AS p"),
    "fdd_room_findings": (HOTEL, "RETURN {card: null, limit: 5000} AS p"),
    "fdd_shared_cause": (
        HOTEL,
        "MATCH (:Rule {id: 'guest_room_unrented_setback'})<-[:DETECTED_BY]-(f:Finding) "
        "WITH collect(f.id) AS ids RETURN {findings: ids, scope: null, limit: 1000} AS p",
    ),
    "fl_client_signature": (
        CLIENT,
        "RETURN {use_groups: ['Education', 'Office', 'Lodging/residential', "
        "'Entertainment/public assembly', 'Public services', 'Other']} AS p",
    ),
    "fl_contamination": (FEDERATION, "MATCH (c:Client) WITH c LIMIT 1 RETURN {client: c.id, round: 1} AS p"),
    "fl_model_lineage": (
        FEDERATION,
        "MATCH (m:ModelVersion) WHERE NOT EXISTS { (:ModelVersion)-[:DERIVED_FROM]->(m) } "
        "WITH m LIMIT 1 RETURN {model: m.id} AS p",
    ),
    "fl_similar_clients": (
        FEDERATION,
        "MATCH (c:Client) WHERE c.signature IS NOT NULL WITH c LIMIT 1 "
        "RETURN {signature: c.signature, k: 3} AS p",
    ),
    "mv_anomalies": (CAMPUS, "RETURN {meter: null, since: null, until: null, limit: 500} AS p"),
    "portfolio_energy_by_month": (
        PORTFOLIO,
        "RETURN {building: null, since: '2024-01-01', until: '2026-12-31', limit: 500} AS p",
    ),
    "portfolio_outcomes": (PORTFOLIO, "RETURN {limit: 500} AS p"),
    "portfolio_repeat_causes": (PORTFOLIO, "RETURN {min_sites: 1, limit: 500} AS p"),
    "portfolio_rule_waste": (PORTFOLIO, "RETURN {limit: 500} AS p"),
    "portfolio_sites": (PORTFOLIO, "RETURN {} AS p"),
    "mv_outcomes": (CAMPUS, "RETURN {limit: 500} AS p"),
    "mv_unverified_interventions": (CAMPUS, "RETURN {limit: 500} AS p"),
    "web_audit_events": (CAMPUS, "RETURN {limit: 500} AS p"),
    "web_day_shapes": (
        CAMPUS,
        "MATCH (d:DayProfile) WITH d ORDER BY d.day DESC, d.id LIMIT 50 RETURN {days: collect(d.id)} AS p",
    ),
    "web_explore_campus": (CAMPUS, "RETURN {} AS p"),
    "web_explore_faults": (CAMPUS, "RETURN {} AS p"),
    "web_explore_rules": (CAMPUS, "RETURN {} AS p"),
    "web_live_state": (CAMPUS, "MATCH (s:Site) WITH s ORDER BY s.id LIMIT 1 RETURN {site: s.id} AS p"),
    "web_savings_outcomes": (CAMPUS, "RETURN {limit: 50} AS p"),
    "web_savings_waiting": (CAMPUS, "RETURN {limit: 50} AS p"),
    "web_today_context": (CAMPUS, "RETURN {limit: 500} AS p"),
    "web_today_outcome": (CAMPUS, f"{_CARD} RETURN {{card: c.id}} AS p"),
    "web_today_path": (CAMPUS, f"{_CARD} RETURN {{card: c.id}} AS p"),
}
"""For each entry: the store it runs on and a statement returning its parameters as one map ``p``."""


@pytest.fixture(scope="module")
def catalogue() -> Catalog:
    return Catalog.load(REPO / "queries")


@pytest.fixture(scope="module")
def stores() -> Iterator[dict[str, relate.Connection]]:
    wanted = {store for store, _ in PARAMS.values()}
    missing = sorted(name for name in wanted if not (STORES / f"{name}.rl").exists())
    if missing:
        pytest.skip(f"committed stores not built: {missing}")
    opened = {name: relate.connect(str(STORES / f"{name}.rl"), read_only=True) for name in wanted}
    yield opened
    for db in opened.values():
        db.close()


def _p95(samples: list[float]) -> float:
    return sorted(samples)[min(len(samples) - 1, int(0.95 * len(samples)))]


def test_every_catalogue_entry_has_a_perf_case(catalogue: Catalog) -> None:
    assert {q.id for q in catalogue.of_kind("catalog")} == set(PARAMS)


@pytest.mark.parametrize("query_id", sorted(PARAMS))
def test_the_query_stays_inside_its_budget(
    query_id: str, catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    store, derive = PARAMS[query_id]
    db = stores[store]
    query: Query = catalogue.get(query_id)
    found = db.execute(derive).fetchall()
    assert found, f"{query_id}: no parameters in {store}"
    params: dict[str, Any] = dict(found[0]["p"])
    for _ in range(WARMUP):
        run(db, query, params)
    # A busy machine can spike one run; the budget is held only if a second measurement fails too.
    for _ in range(ATTEMPTS):
        with obs.capture() as seen:
            for _ in range(RUNS):
                run(db, query, params)
        assert len(seen.traces) == RUNS and not any(t.timed_out for t in seen.traces)
        times = [t.ms for t in seen.traces]
        median, p95 = statistics.median(times), _p95(times)
        if median <= MEDIAN_MS and p95 <= P95_MS:
            break
    assert median <= MEDIAN_MS, f"{query_id}: median {median:.1f} ms over {MEDIAN_MS} ms"
    assert p95 <= P95_MS, f"{query_id}: p95 {p95:.1f} ms over {P95_MS} ms"
