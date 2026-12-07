"""Every catalogue query stays inside its time budget on the committed stores of both sites.

Budget (ADR 0023 and the build checklist): median at most 100 ms and p95 at most 150 ms per
query and site, measured by the ``QueryTrace`` that ``barid.store.run`` emits, on a store opened
read-only after two warm-up runs. The calls are the plan table's (``scripts/query_plans.py``):
each query with parameters drawn from the store it runs on, on the campus and on the hotel (the
federated-learning queries on the federation's own stores). A new catalogue entry adds its
parameters to ``CASES`` there, so no query escapes the budget on either site.
"""

from __future__ import annotations

import importlib.util
import statistics
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import relate

from barid import obs
from barid.catalog import Catalog, Query
from barid.store import run

REPO = Path(__file__).resolve().parents[2]
STORES = REPO / "stores"
MEDIAN_MS, P95_MS = 100.0, 150.0
WARMUP, RUNS, ATTEMPTS = 2, 20, 2


def _plans() -> ModuleType:
    spec = importlib.util.spec_from_file_location("query_plans", REPO / "scripts" / "query_plans.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("query_plans", module)
    spec.loader.exec_module(module)
    return module


PLANS = _plans()
CALLS = [(qid, site) for qid in sorted(PLANS.CASES) for site in PLANS.sites_of(qid)]
"""Every query on every site it runs on."""


@pytest.fixture(scope="module")
def catalogue() -> Catalog:
    return Catalog.load(REPO / "queries")


@pytest.fixture(scope="module")
def stores() -> Iterator[dict[str, relate.Connection]]:
    missing = sorted(name for name in PLANS.SITES.values() if not (STORES / f"{name}.rl").exists())
    if missing:
        pytest.skip(f"committed stores not built: {missing}")
    opened = {
        site: relate.connect(str(STORES / f"{name}.rl"), read_only=True) for site, name in PLANS.SITES.items()
    }
    yield opened
    for db in opened.values():
        db.close()


def _p95(samples: list[float]) -> float:
    return sorted(samples)[min(len(samples) - 1, int(0.95 * len(samples)))]


def test_every_catalogue_entry_has_a_perf_case(catalogue: Catalog) -> None:
    assert {q.id for q in catalogue.of_kind("catalog")} == set(PLANS.CASES)


def test_every_site_query_runs_on_both_sites() -> None:
    both = {PLANS.CAMPUS, PLANS.HOTEL}
    assert all(set(PLANS.sites_of(qid)) == both for qid in PLANS.CASES if not PLANS.reads_its_own_store(qid))


@pytest.mark.parametrize(("query_id", "site"), CALLS, ids=[f"{q}-{s}" for q, s in CALLS])
def test_the_query_stays_inside_its_budget(
    query_id: str, site: str, catalogue: Catalog, stores: dict[str, relate.Connection]
) -> None:
    db = stores[site]
    query: Query = catalogue.get(query_id)
    params: dict[str, Any] = PLANS.params_for(db, query_id, site)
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
    assert median <= MEDIAN_MS, f"{query_id} on the {site}: median {median:.1f} ms over {MEDIAN_MS} ms"
    assert p95 <= P95_MS, f"{query_id} on the {site}: p95 {p95:.1f} ms over {P95_MS} ms"
