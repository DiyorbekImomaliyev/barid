"""The sample campus follows the same contracts as a real store."""

from __future__ import annotations

from typing import Any

import pytest

from barid.export.sample import Sample
from barid.mv.impact import DEFAULT_FACTORS, MeterKind, meter_unit
from barid.mv.outcome import Verdict, check_outcome
from barid.schema import Label, Rel
from barid.store import open_store


def _outcomes(sample: Sample) -> list[dict[str, Any]]:
    db = open_store(sample.path, read_only=True)
    try:
        query = (
            f"MATCH (:{Label.INTERVENTION})-[:{Rel.VERIFIED_BY}]->(o:{Label.OUTCOME}) "
            "RETURN properties(o) AS p"
        )
        return [dict(row["p"]) for row in db.execute(query).fetchall()]
    finally:
        db.close()


def test_outcome_follows_the_contract(sample: Sample) -> None:
    (outcome,) = _outcomes(sample)
    check_outcome(outcome)
    assert outcome["id"] == "SMP-I-001-outcome"
    assert outcome["simulated"] is True
    assert outcome["verdict"] in set(Verdict)
    assert outcome["ci_low"] < outcome["saved_kwh"] < outcome["ci_high"]


def test_outcome_uses_the_cited_factors(sample: Sample) -> None:
    (outcome,) = _outcomes(sample)
    assert (outcome["meter_kind"], outcome["unit"]) == (MeterKind.ELECTRICITY, "kWh")
    assert outcome["grid_kgco2_per_kwh"] == DEFAULT_FACTORS.grid_kgco2_per_kwh
    assert outcome["tariff_qar_per_kwh"] == DEFAULT_FACTORS.tariff_qar_per_kwh
    # An electricity saving has no thermal step: the plant electricity is the saving itself.
    assert "plant_kw_per_tr" not in outcome
    assert outcome["saved_kwh_elec"] == pytest.approx(outcome["saved_kwh"], abs=0.1)
    assert outcome["saved_tco2"] == pytest.approx(
        outcome["saved_kwh_elec"] * DEFAULT_FACTORS.grid_kgco2_per_kwh / 1000, abs=0.01
    )


def test_outcome_matches_the_series_beside_it(sample: Sample) -> None:
    (outcome,) = _outcomes(sample)
    reporting = [p for p in sample.mv if p.day.isoformat() >= outcome["reporting_start"]]
    assert outcome["saved_kwh"] == pytest.approx(sum(p.baseline - p.actual for p in reporting), rel=1e-6)
    assert outcome["true_in_interval"] is True


def test_meters_name_their_kind_and_unit(sample: Sample) -> None:
    db = open_store(sample.path, read_only=True)
    try:
        rows = db.execute(
            f"MATCH (m:{Label.METER}) RETURN DISTINCT m.kind AS kind, m.unit AS unit"
        ).fetchall()
    finally:
        db.close()
    assert {(r["kind"], r["unit"]) for r in rows} == {(str(k), meter_unit(k)) for k in MeterKind}
