"""The M&V catalogue queries against a small ledger."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from barid.catalog import Catalog
from barid.mv.impact import MeterKind
from barid.mv.outcome import Measurement, outcome_properties, record_outcome
from barid.mv.savings import verify_savings
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]


def test_outcome_and_backlog_queries(make_building: Callable[..., pd.DataFrame]) -> None:
    catalog = Catalog.load(REPO / "queries")
    db = open_store(":memory:")
    db.execute(
        "CREATE (:Intervention {id: 'I1', action: 'standby', status: 'applied'}), "
        "(:Intervention {id: 'I2', action: 'reset', status: 'proposed'}), (:Zone {id: 'Z1'}), "
        "(:Judgment {id: 'J1', model: 'test', claim: 'standby would save energy'})"
    ).consume()
    db.execute(
        "MATCH (i:Intervention {id: 'I1'}), (z:Zone {id: 'Z1'}), (i2:Intervention {id: 'I2'}), "
        "(j:Judgment {id: 'J1'}) CREATE (i)-[:APPLIED_TO]->(z), (j)-[:RECOMMENDS]->(i2)"
    ).consume()
    baseline = make_building("2016-01-01", 24 * 366, seed=1)
    reporting = make_building("2017-01-01", 24 * 90, seed=2)
    reporting["load_kwh"] *= 0.9
    result, _ = verify_savings(baseline, reporting)
    measurement = Measurement(
        "Z1-M-CHW",
        MeterKind.CHILLED_WATER,
        (dt.date(2016, 1, 1), dt.date(2016, 12, 31)),
        (dt.date(2017, 1, 1), dt.date(2017, 3, 31)),
    )
    props = outcome_properties(result, measurement, simulated=True, selected_baseline="TOWT")
    record_outcome(db, "I1", props)
    outcomes = db.execute(catalog.get("mv_outcomes").statement, {"limit": 10}).fetchall()
    assert [r["intervention"] for r in outcomes] == ["I1"]
    assert outcomes[0]["applied_to"] == ["Z1"]
    assert outcomes[0]["simulated"] is True
    assert outcomes[0]["verdict"] == "verified"
    assert outcomes[0]["unit"] == "kWh_th"
    assert outcomes[0]["saved_tco2"] > 0
    backlog = db.execute(catalog.get("mv_unverified_interventions").statement, {"limit": 10}).fetchall()
    assert [(r["intervention"], r["recommended_by"]) for r in backlog] == [("I2", ["J1"])]
    db.close()
