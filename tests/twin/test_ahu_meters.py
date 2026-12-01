"""The chilled-water meter on every air-handling unit: its graph shape and its sum rule."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
import relate

from barid.store import open_store
from barid.twin.scenario import CampusScenario
from barid.twin.simulate import (
    COMMS_COOLING_W_M2,
    NOISE,
    SimulationResult,
    _noise,  # pyright: ignore[reportPrivateUsage]
    ahu_meter_id,
)

ROUNDING_KWH = 0.05
"""Half of the last published decimal (meters are rounded to 0.1 kWh_th)."""


def _reading(result: SimulationResult, meter: str) -> npt.NDArray[np.float64]:
    """The relative reading factor of a building meter: ``1 + its seeded sensor error``."""
    return 1.0 + _noise(result.campus.seed, meter, len(result.index), NOISE["meter"])


def test_every_ahu_has_one_chilled_water_meter(campus: CampusScenario, result: SimulationResult) -> None:
    ahus = [a.id for b in campus.buildings for a in b.ahus]
    assert len(ahus) == len(set(ahus)) > 0
    for ahu in ahus:
        info = result.stream_info[ahu_meter_id(ahu)]
        assert (info.kind, info.unit, info.brick_class) == ("chilledwater", "kWh_th", "Chilled_Water_Meter")
        assert info.building in {b.id for b in campus.buildings}
        assert ahu_meter_id(ahu) in campus.entity_ids


def test_a_building_meter_is_its_ahu_meters_plus_the_loads_no_ahu_carries(
    campus: CampusScenario, result: SimulationResult
) -> None:
    """Per building and hour: meter = sum of AHU meters + (fan-coil units + communications) load.

    Fan-coil units and the communications rooms take chilled water but no AHU serves them.
    Every meter reads the same ETS signal, so the relation holds on the published values to
    rounding: at most one 0.05 kWh_th error per published number in the sum.
    """
    layout, run = result.layout, result.actual
    for b, building in enumerate(campus.buildings):
        meter = f"{building.code}-M-CHW"
        ahu_sum = sum(result.streams[ahu_meter_id(a.id)] for a in building.ahus)
        in_building = layout.unit_building == b
        fcu_w = run.unit_delivered_w[:, in_building & ~layout.unit_is_ahu].sum(axis=1)
        comms_w = COMMS_COOLING_W_M2 * layout.building_gross_m2[b]
        other = (fcu_w + comms_w) / 1000.0 * _reading(result, meter)
        error = np.abs(result.streams[meter] - ahu_sum - other)
        assert error.max() <= ROUNDING_KWH * (len(building.ahus) + 1) + 1e-6, building.id


def test_the_building_meter_keeps_its_own_formula(campus: CampusScenario, result: SimulationResult) -> None:
    """Adding meters leaves the building meters as they were: the load times its own seeded error."""
    for b, building in enumerate(campus.buildings):
        meter = f"{building.code}-M-CHW"
        expected = np.round(result.actual.building_chw_w[:, b] / 1000.0 * _reading(result, meter), 1)
        np.testing.assert_array_equal(result.streams[meter], expected)


@pytest.fixture
def db(campus_store: Path) -> Iterator[relate.Connection]:
    conn = open_store(campus_store, read_only=True)
    yield conn
    conn.close()


def test_ahu_meters_meter_their_ahu_and_nothing_else(db: relate.Connection, campus: CampusScenario) -> None:
    rows = db.execute(
        "MATCH (m:Meter)-[:METERS]->(a:AHU) RETURN m.id AS meter, a.id AS ahu, m.kind AS kind, "
        "m.unit AS unit, m.simulated AS sim"
    ).fetchall()
    expected = {ahu_meter_id(a.id): a.id for b in campus.buildings for a in b.ahus}
    assert {r["meter"]: r["ahu"] for r in rows} == expected
    assert {(r["kind"], r["unit"], r["sim"]) for r in rows} == {("chilledwater", "kWh_th", True)}


def test_building_queries_still_see_only_the_building_meters(db: relate.Connection) -> None:
    rows = db.execute(
        "MATCH (b:Building)<-[:METERS]-(m:Meter {kind: 'chilledwater'}) RETURN b.id AS b, m.id AS m"
    ).fetchall()
    assert len(rows) == 4
    assert not any("AHU" in r["m"] for r in rows)


def test_ahu_meters_have_a_day_profile_per_day(db: relate.Connection, result: SimulationResult) -> None:
    n_ahu = int(db.execute("MATCH (:Meter)-[:METERS]->(:AHU) RETURN count(*) AS v").fetchall()[0]["v"])
    profiles = db.execute(
        "MATCH (m:Meter)-[:METERS]->(:AHU) WITH m MATCH (m)-[:HAS_DAY]->(d:DayProfile) RETURN count(d) AS v"
    ).fetchall()[0]["v"]
    assert n_ahu > 0 and profiles == n_ahu * len(result.days)
