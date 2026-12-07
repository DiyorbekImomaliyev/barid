"""How much of the store each catalogue query reads, on both sites, and the table that shows it.

``scripts/query_plans.py`` profiles every catalogue query on the campus and the hotel (the
federated-learning queries on their own stores). Db hits and rows are deterministic for a store
and a statement, so the committed table (``reports/relate/query-plans.json``) must match a fresh
run, and every query must stay under its reviewed ceiling (``db_hit_ceilings.toml``). The planner's
own warnings are checked on both sites too: no statement reads every node of the store, joins two
patterns by a cartesian product, or uses a form 1.4 deprecates.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import relate

from barid.catalog import Catalog

REPO = Path(__file__).resolve().parents[2]
CEILINGS: dict[str, dict[str, int]] = tomllib.loads(
    (Path(__file__).with_name("db_hit_ceilings.toml")).read_text("utf-8")
)
REFUSED = {
    "Relate.Notification.Statement.AllNodesScan",
    "Neo.ClientNotification.Statement.CartesianProduct",
    "Neo.ClientNotification.Statement.FeatureDeprecationWarning",
}
"""Planner notifications no catalogue query, rule or check may raise on a site's store (the
store-wide checks that look at every node by design aside)."""
EVERY_NODE = {
    "check_addressable_missing",
    "check_finding_has_label",
    "check_no_personal_data",
    "check_portfolio_aggregates_only",
    "check_primary_label",
}
"""Checks whose job is to read every node: a label or a property no node may lack, or (the portfolio's)
a label no node may carry."""


def _plans() -> ModuleType:
    spec = importlib.util.spec_from_file_location("query_plans", REPO / "scripts" / "query_plans.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("query_plans", module)
    spec.loader.exec_module(module)
    return module


PLANS = _plans()


@pytest.fixture(scope="module")
def measures() -> dict[str, dict[str, Any]]:
    try:
        return PLANS.measure_all(timed=False)
    except FileNotFoundError as missing:
        pytest.skip(str(missing))


def test_every_query_and_site_has_a_ceiling() -> None:
    expected = {(site, qid) for qid in PLANS.CASES for site in PLANS.sites_of(qid)}
    assert {(site, qid) for site, table in CEILINGS.items() for qid in table} == expected


def test_every_query_reads_under_its_ceiling(measures: dict[str, dict[str, Any]]) -> None:
    over = {
        f"{qid} on the {site}": f"{m.db_hits:,} db hits, ceiling {CEILINGS[site][qid]:,}"
        for qid, by_site in measures.items()
        for site, m in by_site.items()
        if m.db_hits > CEILINGS[site][qid]
    }
    assert not over


def test_the_committed_plan_table_is_current(measures: dict[str, dict[str, Any]]) -> None:
    """Regenerate with ``uv run python scripts/query_plans.py`` when a query or a store changes."""
    committed = json.loads(PLANS.JSON_OUT.read_text("utf-8"))
    written = {
        q["id"]: {site: {k: v for k, v in m.items() if k != "ms"} for site, m in q["sites"].items()}
        for q in committed["queries"]
    }
    assert written == PLANS.expectation(measures)


def _codes(db: relate.Connection, statement: str) -> set[str]:
    notes = db.execute("EXPLAIN " + statement).consume().notifications
    return {n["code"] if isinstance(n, dict) else n.code for n in notes}


PROBES = {
    "MATCH (a) WHERE a.name = $name RETURN a.id LIMIT 1": "Relate.Notification.Statement.AllNodesScan",
    "MATCH (a:Zone), (b:Room) RETURN a.id, b.id LIMIT 1": "Neo.ClientNotification.Statement.CartesianProduct",
}
"""Statements that raise two of the refused codes, so the test cannot pass on a misspelt code."""


def test_no_statement_scans_the_store_or_joins_by_a_cartesian_product() -> None:
    catalogue = Catalog.load(REPO / "queries")
    statements = [q for kind in ("catalog", "rules", "checks") for q in catalogue.of_kind(kind)]
    found: dict[str, list[str]] = {}
    with PLANS.open_sites() as dbs:
        for site in (PLANS.CAMPUS, PLANS.HOTEL):
            for probe, code in PROBES.items():
                assert code in _codes(dbs[site], probe), probe
            for query in statements:
                if PLANS.reads_its_own_store(query.id) or query.id in EVERY_NODE:
                    continue
                if codes := _codes(dbs[site], query.statement) & REFUSED:
                    found[f"{query.id} on the {site}"] = sorted(codes)
    assert not found
