"""The portfolio store: what the site stores add up to, with nothing below building level.

Each answer the committed portfolio gives is checked against the same figure computed another way
from the committed site stores and their meter streams, so the tests hold whatever the sites hold.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import relate

from barid.catalog import Catalog
from barid.mv.impact import MeterKind, impact
from barid.paths import BuildContext
from barid.schema import stamp_labels
from barid.schema.portfolio import PORTFOLIO_LABELS, apply_portfolio_schema
from barid.stores.portfolio import (
    PORTFOLIO_ID,
    SITE_STORES,
    SiteExtract,
    build_portfolio_store,
    fingerprint,
    flagged,
    write_portfolio,
)
from barid.stores.registry import STORES, build_order

REPO = Path(__file__).resolve().parents[2]
BUNDLES = REPO / "stores"
CATALOG = Catalog.load(REPO / "queries")
CHECKS = {c.id: c for c in CATALOG.of_kind("checks") if c.id.startswith("check_portfolio_")}


# --- The registry ---------------------------------------------------------------------------------


def test_the_portfolio_is_built_after_the_sites_it_adds_up() -> None:
    spec = STORES[PORTFOLIO_ID]
    assert set(spec.after) == set(SITE_STORES)
    assert spec.schema == "barid.schema.portfolio:apply_portfolio_schema"
    order = build_order(STORES)
    assert all(order.index(site) < order.index(PORTFOLIO_ID) for site in SITE_STORES)
    assert all(STORES[site].schema == "barid.schema:apply_schema" for site in SITE_STORES)


# --- The writer and its checks, on a portfolio of two tiny sites ----------------------------------

_DAY = dt.date(2025, 6, 1)
_RAMADAN = {
    "id": "EV-RAMADAN-1446",
    "kind": "ramadan",
    "name": "Ramadan 1446",
    "first_day": dt.date(2025, 3, 1),
    "last_day": dt.date(2025, 3, 29),
}
_LOW_DT = {"id": "ets_low_delta_t", "title": "Low delta-T", "safety_floor": False, "phrase": "delta-T low"}


def _site(n: int, *, kwh_th: float = 100.0) -> SiteExtract:
    """Site ``S<n>`` with one building ``B<n>``, one open low delta-T finding priced 1,200 kWh a year
    (site 1 only), Ramadan, one measured fix (site 1 only) and one month of energy."""
    building = f"B{n}"
    cooling = round(impact(kwh_th, MeterKind.CHILLED_WATER).saved_kwh_elec, 1)
    measured = [
        {
            "id": "I1",
            "kind": "zone_standby",
            "status": "approved",
            "start": _DAY,
            "building": building,
            "causes": ["low_delta_t"],
            "outcome": {
                "id": "I1-outcome",
                "verdict": "verified",
                "unit": "kWh_th",
                "saved_kwh": 400.0,
                "saved_kwh_elec": 102.4,
                "simulated": True,
                "reporting_start": "2025-06-01",
                "reporting_end": "2025-12-31",
            },
        }
    ]
    return SiteExtract(
        store={
            "id": f"site-{n}",
            "title": f"Site {n}",
            "licence": "CC BY 4.0",
            "schema_version": "2.0.0",
            "relate_version": relate.__version__,
            "ledger_head": None,
            "nodes": 10,
            "relationships": 9,
            "fingerprint": "sha256:0",
        },
        site={"id": f"S{n}", "name": f"Site {n}", "tz": "Asia/Qatar", "simulated": True},
        buildings=[
            {
                "id": building,
                "name": f"Building {n}",
                "use_type": "office",
                "floor_area_m2": 1000.0,
                "keys": None,
                "stars": None,
                "year_built": 2010,
            }
        ],
        plant=[
            {
                "plant": f"P{n}",
                "plant_name": f"Plant {n}",
                "capacity_tr": 100.0,
                "ets": f"ETS-{n}",
                "contracted_tr": 50.0,
                "building": building,
            }
        ],
        rules=[_LOW_DT],
        findings=[
            {
                "finding": f"F{n}",
                "status": "open",
                "cause": "low_delta_t",
                "rule": "ets_low_delta_t",
                "building": building,
                "first_day": _DAY,
                "last_day": _DAY + dt.timedelta(days=20),
            }
        ],
        open_cards=[
            {
                "card": f"C-F{n}",
                "building": building,
                "rule": "ets_low_delta_t",
                "state": "new",
                "basis": "estimate" if n == 1 else "none",
                "kwh": 1200.0 if n == 1 else None,
                "period": "per year if it continues, at its rate since 01 Jun 2025" if n == 1 else None,
            }
        ],
        measured=measured if n == 1 else [],
        events=[_RAMADAN],
        energy=[
            {
                "building": building,
                "month": "2025-03",
                "kwh": round(100.0 + cooling, 1),
                "building_kwh": 100.0,
                "cooling_kwh": cooling,
                "cooling_kwh_th": kwh_th,
                "hours": 744,
            }
        ],
    )


@pytest.fixture
def tiny() -> Iterator[relate.Connection]:
    db = relate.connect(":memory:")
    apply_portfolio_schema(db)
    write_portfolio(db, [_site(1), _site(2)])
    stamp_labels(db)
    yield db
    db.close()


def _violations(db: relate.Connection) -> dict[str, int]:
    return {cid: len(db.execute(c.statement).fetchall()) for cid, c in CHECKS.items()}


def test_two_sites_share_their_rule_and_calendar(tiny: relate.Connection) -> None:
    shared = tiny.execute(
        "MATCH (r:Rule) RETURN r.id AS rule, COUNT { (r)<-[:RUNS]-(:Site) } AS sites, "
        "COUNT { (r)<-[:FLAGGED_BY]-(:Building) } AS buildings"
    ).fetchall()
    assert [dict(r) for r in shared] == [{"rule": "ets_low_delta_t", "sites": 2, "buildings": 2}]
    ramadan = tiny.execute(
        "MATCH (e:Event)-[:AFFECTS]->(s:Site) WITH e, collect(s.id) AS sites "
        "MATCH (e)-[:DURING]->(m:Month) RETURN sites, collect(m.id) AS months"
    ).fetchall()
    assert sorted(ramadan[0]["sites"]) == ["S1", "S2"] and ramadan[0]["months"] == ["2025-03"]


def test_a_tiny_portfolio_passes_every_portfolio_check(tiny: relate.Connection) -> None:
    assert len(CHECKS) == 3
    assert _violations(tiny) == dict.fromkeys(CHECKS, 0)


DEFECTS: dict[str, tuple[str, int]] = {
    "check_portfolio_aggregates_only": (
        "MATCH (b:Building {id: 'B1'}) CREATE (b)-[:HAS_FLOOR]->(:Floor:Addressable {id: 'B1-L1'}), "
        "(:Zone:Addressable {id: 'B1-L1-Z1'})",
        3,
    ),
    "check_portfolio_links_back": (
        "CREATE (:Site {id: 'S3', simulated: true, plant_kw_per_tr: 0.9}), (:Building {id: 'B3'}), "
        "(:ETS {id: 'ETS-3'}), (:Intervention {id: 'I3', kind: 'k', status: 'approved'}), "
        "(:SiteStore {id: 'site-3', title: 't', licence: 'l', schema_version: '2.0.0', fingerprint: 'x', "
        "nodes: 1, relationships: 0})",
        5,
    ),
    "check_portfolio_tallies": (
        "MATCH (:Building {id: 'B1'})-[f:FLAGGED_BY]->() SET f.open_findings = f.findings + 1 "
        "WITH 1 AS x MATCH (:Building {id: 'B2'})-[f:FLAGGED_BY]->() SET f.open_kwh_per_year = 5.0 "
        "WITH 1 AS y MATCH (:Building {id: 'B1'})-[u:USED]->() SET u.kwh = u.kwh + 1 "
        "WITH 1 AS z MATCH (:Building {id: 'B2'})-[u:USED]->() SET u.cooling_kwh = u.cooling_kwh * 2",
        3,
    ),
}
"""Per portfolio check: a write that breaks it and the rows it reports."""


def test_every_portfolio_check_has_a_defect() -> None:
    assert set(DEFECTS) == set(CHECKS)


@pytest.mark.parametrize("check_id", sorted(DEFECTS))
def test_each_portfolio_check_reports_its_defect(tiny: relate.Connection, check_id: str) -> None:
    statement, rows = DEFECTS[check_id]
    tiny.execute(statement).consume()
    assert len(tiny.execute(CHECKS[check_id].statement).fetchall()) == rows


def test_open_kwh_counts_only_cards_priced_a_year_ahead() -> None:
    finding = {"status": "open", "first_day": _DAY, "last_day": _DAY, "building": "B", "rule": "r"}
    findings = [finding | {"finding": "F1"}, finding | {"finding": "F2"}, finding | {"finding": "F3"}]
    cards = [
        {
            "card": "C1",
            "building": "B",
            "rule": "r",
            "state": "new",
            "basis": "estimate",
            "kwh": 10.0,
            "period": "per year if",
        },
        {"card": "C2", "building": "B", "rule": "r", "state": "approved", "basis": "estimate", "kwh": 7.0}
        | {"period": "the window"},
        {"card": "C3", "building": "B", "rule": "r", "state": "suppressed", "basis": "none", "kwh": None}
        | {"period": None},
    ]
    [edge] = flagged(findings, cards, "s")
    assert edge["props"]["open_cards"] == 3 and edge["props"]["open_kwh_per_year"] == 10.0
    # Three open findings on three cards, of which one still needs a person: decided and
    # put-aside cards are open but not to decide.
    assert (edge["props"]["open_findings"], edge["props"]["cards_to_decide"]) == (3, 1)
    [unpriced] = flagged(findings, cards[1:], "s")
    assert unpriced["props"]["open_kwh_per_year"] is None  # nothing priced is not zero
    with pytest.raises(ValueError, match="found nothing"):
        flagged(findings, [cards[0] | {"rule": "other"}], "s")


def test_sites_that_disagree_on_a_shared_rule_stop_the_build() -> None:
    other = _site(2)
    other.rules = [_LOW_DT | {"title": "Something else"}]
    db = relate.connect(":memory:")
    apply_portfolio_schema(db)
    with pytest.raises(ValueError, match="disagree on rule ets_low_delta_t"):
        write_portfolio(db, [_site(1), other])
    db.close()


# --- The committed portfolio against the committed site stores ------------------------------------


@pytest.fixture(scope="module")
def stores() -> Iterator[dict[str, relate.Connection]]:
    names = (PORTFOLIO_ID, *SITE_STORES)
    missing = [n for n in names if not (BUNDLES / f"{n}.rl").exists()]
    if missing:
        pytest.skip(f"committed stores not built: {missing}")
    opened = {n: relate.connect(str(BUNDLES / f"{n}.rl"), read_only=True) for n in names}
    yield opened
    for db in opened.values():
        db.close()


def _all(db: relate.Connection, statement: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute(statement, params or {}).fetchall()]


def _run(db: relate.Connection, query_id: str, **params: Any) -> list[dict[str, Any]]:
    return _all(db, CATALOG.get(query_id).statement, params)


def test_it_holds_only_building_level_labels(stores: dict[str, relate.Connection]) -> None:
    labels = {
        label for r in _all(stores[PORTFOLIO_ID], "MATCH (n) RETURN labels(n) AS l") for label in r["l"]
    }
    assert labels <= PORTFOLIO_LABELS
    assert "Zone" not in labels and "Meter" not in labels and "Fault" not in labels


_UNDECLARED = {
    "primary_label",  # every Barid store stamps it
    "barid_version",  # the Bundle's provenance
    "year_built",  # the Building's, as the site store holds it
    # an outcome's M&V statistics, as the site store holds them
    "meter_kind",
    "saved_pct",
    "saved_tco2",
    "confidence",
    "verdict_reason",
    "baseline_meets_g14",
    "cv_rmse",
    "nmbe",
    "fsu_68",
}
"""Properties the portfolio keeps that its graph type does not declare: aggregates and provenance."""


def test_no_reading_or_guest_field_is_in_it(stores: dict[str, relate.Connection]) -> None:
    """Every property is one the portfolio graph type declares or one of the few listed above, so
    a point value, a meter reading or a guest's field cannot slip in unnoticed."""
    declared = set(
        re.findall(r"(\w+) ::", (REPO / "src/barid/schema/portfolio_graph_type.cypher").read_text())
    )
    keys = {
        str(r["k"])
        for r in _all(
            stores[PORTFOLIO_ID],
            "MATCH (n) UNWIND keys(n) AS k RETURN DISTINCT k UNION MATCH ()-[r]->() UNWIND keys(r) AS k "
            "RETURN DISTINCT k",
        )
    }
    assert keys - declared - _UNDECLARED == set()
    banned = ("guest", "stay", "room", "name_", "email", "phone", "reading", "value", "timestamp", "stream")
    assert not [k for k in keys if any(word in k for word in banned)]


def test_it_is_the_fingerprinted_add_up_of_the_committed_site_stores(
    stores: dict[str, relate.Connection],
) -> None:
    """A site store rebuilt without the portfolio after it fails here: rebuild the portfolio too."""
    recorded = _all(stores[PORTFOLIO_ID], "MATCH (s:SiteStore) RETURN s.id AS id, s.fingerprint AS f")
    assert {r["id"]: r["f"] for r in recorded} == {sid: fingerprint(stores[sid]) for sid in SITE_STORES}


def test_a_rebuild_gives_the_same_graph(stores: dict[str, relate.Connection], tmp_path: Path) -> None:
    ctx = BuildContext(store_id=PORTFOLIO_ID, root=REPO, work_dir=tmp_path / "work", data_dir=tmp_path)
    build_portfolio_store(ctx)
    rebuilt = relate.connect(str(ctx.work_dir), read_only=True)
    try:
        assert fingerprint(rebuilt) == fingerprint(stores[PORTFOLIO_ID], without=["Bundle"])
    finally:
        rebuilt.close()


def test_the_bundle_states_its_licence_and_sources(stores: dict[str, relate.Connection]) -> None:
    [bundle] = _all(stores[PORTFOLIO_ID], "MATCH (b:Bundle) RETURN b.id AS id, b.sources AS sources")
    assert bundle["id"] == PORTFOLIO_ID
    assert {f"stores/{sid}.rl" for sid in SITE_STORES} <= set(bundle["sources"])


def test_every_id_leads_back_into_its_site_store(stores: dict[str, relate.Connection]) -> None:
    portfolio = stores[PORTFOLIO_ID]
    rows = _all(
        portfolio,
        "MATCH (s:Site)-[:DETAILED_IN]->(st:SiteStore) "
        "RETURN st.id AS store, s.id AS site, COLLECT { "
        "  MATCH (s)<-[:LOCATED_AT]-(b:Building) "
        "  OPTIONAL MATCH (b)<-[:SERVES_BUILDING]-(e:ETS)<-[:SUPPLIES_ETS]-(p:CoolingPlant) "
        "  OPTIONAL MATCH (b)<-[:APPLIED_TO]-(i:Intervention)-[:VERIFIED_BY]->(o:MeasuredOutcome) "
        "  UNWIND [b.id, e.id, p.id, i.id, o.id] AS id WITH id WHERE id IS NOT NULL RETURN DISTINCT id "
        "  LIMIT 1000 } + COLLECT { MATCH (s)-[:RUNS]->(r:Rule) RETURN r.id LIMIT 1000 } "
        "  + COLLECT { MATCH (s)<-[:AFFECTS]-(e:Event) RETURN e.id LIMIT 1000 } AS ids",
    )
    assert sorted(r["store"] for r in rows) == sorted(SITE_STORES)
    for row in rows:
        site = stores[row["store"]]
        found = _all(site, "MATCH (n:Addressable) WHERE n.id IN $ids RETURN n.id AS id", {"ids": row["ids"]})
        assert {r["id"] for r in found} == set(row["ids"]), row["store"]
        assert _all(site, "MATCH (s:Site) RETURN s.id AS id") == [{"id": row["site"]}]


_FINDINGS = (
    "MATCH (f:Finding)-[:DETECTED_BY]->(r:Rule) "
    "RETURN r.id AS rule, f.diagnosis AS cause, f.status = 'open' AS open, count(f) AS n"
)
_PRICED = (
    "MATCH (c:InboxItem)-[:RAISED_FOR]->(f:Finding {status: 'open'})-[:DETECTED_BY]->(r:Rule) "
    "WHERE c.value_basis = 'estimate' AND c.value_period STARTS WITH 'per year' "
    "RETURN r.id AS rule, c.value_kwh AS kwh"
)


def test_rule_waste_adds_up_the_site_stores(stores: dict[str, relate.Connection]) -> None:
    """Which rule wastes the most: every rule's findings and priced open cards, over both sites."""
    findings: Counter[str] = Counter()
    still_open: Counter[str] = Counter()
    priced: dict[str, float] = defaultdict(float)
    for sid in SITE_STORES:
        for r in _all(stores[sid], _FINDINGS):
            findings[r["rule"]] += r["n"]
            still_open[r["rule"]] += r["n"] if r["open"] else 0
        for r in _all(stores[sid], _PRICED):
            priced[r["rule"]] += r["kwh"]
    rows = _run(stores[PORTFOLIO_ID], "portfolio_rule_waste", limit=500)
    assert {r["rule"]: r["findings"] for r in rows} == dict(findings)
    assert {r["rule"]: r["open_findings"] for r in rows} == dict(still_open)
    assert {r["rule"]: r["open_kwh_per_year"] for r in rows if r["open_kwh_per_year"] is not None} == {
        rule: round(kwh, 1) for rule, kwh in priced.items()
    }
    ranked = [r["open_kwh_per_year"] for r in rows if r["open_kwh_per_year"] is not None]
    assert ranked == sorted(ranked, reverse=True) and rows[0]["open_kwh_per_year"] == max(ranked)


def test_repeat_causes_are_the_diagnoses_several_sites_share(stores: dict[str, relate.Connection]) -> None:
    sites_of: dict[str, set[str]] = defaultdict(set)
    for sid in SITE_STORES:
        [site] = _all(stores[sid], "MATCH (s:Site) RETURN s.id AS id")
        for r in _all(stores[sid], _FINDINGS):
            if r["cause"]:
                sites_of[r["cause"]].add(site["id"])
    every = _run(stores[PORTFOLIO_ID], "portfolio_repeat_causes", min_sites=1, limit=500)
    assert {r["cause"]: r["sites"] for r in every} == {c: sorted(s) for c, s in sites_of.items()}
    repeated = _run(stores[PORTFOLIO_ID], "portfolio_repeat_causes", min_sites=2, limit=500)
    assert {r["cause"] for r in repeated} == {c for c, s in sites_of.items() if len(s) >= 2}
    for row in every:
        assert sum(p["findings"] for p in row["places"]) == row["findings"]


def test_outcomes_are_every_measured_fix_with_its_electricity(stores: dict[str, relate.Connection]) -> None:
    expected = {
        r["id"]: r["kwh"]
        for sid in SITE_STORES
        for r in _all(
            stores[sid],
            "MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome) RETURN i.id AS id, o.saved_kwh_elec AS kwh",
        )
    }
    rows = _run(stores[PORTFOLIO_ID], "portfolio_outcomes", limit=500)
    assert {r["intervention"]: r["saved_kwh"] for r in rows} == expected
    assert all(r["simulated"] is True and r["verdict"] for r in rows)


def _meters(store_id: str, db: relate.Connection) -> pd.DataFrame:
    """Monthly sums of every building meter, from the stream file, by building, kind and month."""
    meters = _all(
        db,
        "MATCH (m:Meter)-[:METERS]->(b:Building) "
        "RETURN coalesce(m.stream_id, m.id) AS stream, m.kind AS kind, b.id AS building",
    )
    frame = pd.read_parquet(BUNDLES / "timeseries" / store_id / "meters.parquet")
    frame = frame[frame["stream_id"].astype(str).isin([m["stream"] for m in meters])]
    frame = frame.merge(pd.DataFrame(meters), left_on=frame["stream_id"].astype(str), right_on="stream")
    frame["month"] = pd.DatetimeIndex(frame["timestamp"]).tz_convert("Asia/Qatar").strftime("%Y-%m")
    frame["value"] = frame["value"].astype("float64")  # stored as float32: a month's sum needs more
    return frame.groupby(["building", "kind", "month"])["value"].sum().reset_index()


def test_energy_by_month_is_the_meter_streams(stores: dict[str, relate.Connection]) -> None:
    per_kwh_th = impact(1.0, MeterKind.CHILLED_WATER).kwh_elec_per_kwh
    rows = _run(
        stores[PORTFOLIO_ID],
        "portfolio_energy_by_month",
        building=None,
        since="2000-01-01",
        until="2100-12-31",
        limit=500,
    )
    got = {(r["building"], r["month"]): r for r in rows}
    for sid in SITE_STORES:
        sums = _meters(sid, stores[sid])
        for (building, month), part in sums.groupby(["building", "month"]):
            by_kind = dict(zip(part["kind"], part["value"], strict=True))
            row = got.pop((str(building), str(month)))
            assert row["building_kwh"] == pytest.approx(by_kind[MeterKind.ELECTRICITY], abs=0.06)
            assert row["cooling_kwh_th"] == pytest.approx(by_kind[MeterKind.CHILLED_WATER], abs=0.06)
            cooling = by_kind[MeterKind.CHILLED_WATER] * per_kwh_th
            assert row["kwh"] == pytest.approx(by_kind[MeterKind.ELECTRICITY] + cooling, abs=0.06)
    assert got == {}  # no month the streams do not hold


def test_the_calendar_of_a_month_is_its_sites_own(stores: dict[str, relate.Connection]) -> None:
    rows = _run(
        stores[PORTFOLIO_ID],
        "portfolio_energy_by_month",
        building=None,
        since="2025-03-01",
        until="2025-03-31",
        limit=50,
    )
    assert rows and all("ramadan" in r["calendar"] for r in rows)  # Ramadan 1446 began 1 March 2025
    campus_only = {"academic_term", "holiday", "outdoor_work_ban"}
    assert all(not campus_only & set(r["calendar"]) for r in rows if r["site"] == "QA-DOH-HOTEL")


def test_sites_side_by_side(stores: dict[str, relate.Connection]) -> None:
    rows = _run(stores[PORTFOLIO_ID], "portfolio_sites")
    assert sorted(r["store"] for r in rows) == sorted(SITE_STORES)
    for row in rows:
        site = stores[row["store"]]
        [count] = _all(site, "MATCH (b:Building) RETURN count(b) AS n, sum(b.floor_area_m2) AS area")
        assert (row["buildings"], row["floor_area_m2"]) == (count["n"], round(count["area"]))
        [still] = _all(
            site, "MATCH (:Rule)<-[:DETECTED_BY]-(f:Finding {status: 'open'}) RETURN count(f) AS n"
        )
        assert row["open_findings"] == still["n"]
        # The second count is the one Today and Tonight show: open cards nobody has decided yet.
        [need] = _all(
            site,
            "MATCH (c:InboxItem {state: 'new'})-[:RAISED_FOR]->(f:Finding {status: 'open'})"
            "-[:DETECTED_BY]->(:Rule) RETURN count(c) AS n",
        )
        assert row["cards_to_decide"] == need["n"] <= row["open_findings"]
        energy = _run(
            stores[PORTFOLIO_ID],
            "portfolio_energy_by_month",
            building=None,
            since="2000-01-01",
            until="2100-12-31",
            limit=500,
        )
        months = sorted({r["month"] for r in energy if r["site"] == row["site"]})[-12:]
        year = sum(r["kwh"] for r in energy if r["site"] == row["site"] and r["month"] in months)
        assert row["kwh_last_12_months"] == pytest.approx(year, abs=0.05)
        assert row["last_month"] == months[-1]


def _types(db: relate.Connection) -> dict[tuple[str, str], set[str]]:
    """(label or relationship type, property) to the value types it holds, without NOT NULL."""
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in _all(
        db,
        "MATCH (n) UNWIND keys(n) AS k "
        "RETURN DISTINCT n.primary_label AS owner, k, valueType(n[k]) AS t "
        "UNION MATCH ()-[r]->() UNWIND keys(r) AS k "
        "RETURN DISTINCT type(r) AS owner, k, valueType(r[k]) AS t",
    ):
        found[(str(r["owner"]), str(r["k"]))].add(str(r["t"]).removesuffix(" NOT NULL"))
    return found


def test_a_property_has_the_type_the_site_stores_give_it(stores: dict[str, relate.Connection]) -> None:
    """Every label and relationship the portfolio shares with a site store keeps its property types,
    and a property the portfolio adds to its own labels has the type it has anywhere in the sites."""
    site: dict[tuple[str, str], set[str]] = defaultdict(set)
    for sid in SITE_STORES:
        for key, types in _types(stores[sid]).items():
            site[key] |= types
    by_name: dict[str, set[str]] = defaultdict(set)
    for (_, prop), types in site.items():
        by_name[prop] |= types
    clashes = {
        key: (types, site.get(key) or by_name[key[1]])
        for key, types in _types(stores[PORTFOLIO_ID]).items()
        if (site.get(key) or by_name.get(key[1])) and not types <= (site.get(key) or by_name[key[1]])
    }
    assert clashes == {}
