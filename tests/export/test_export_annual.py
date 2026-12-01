"""Annual building energy: one stated window, and an intensity only for a whole year."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import relate

from barid.export.series import annual_building_energy
from barid.export.wire import ExportError
from barid.store import open_store

_ROOT = Path(__file__).resolve().parents[2]
_CAMPUS = _ROOT / "stores" / "qa-doh-campus.rl"
_CAMPUS_SERIES = _ROOT / "stores" / "timeseries" / "qa-doh-campus"
_END = dt.date(2025, 12, 31)


def _store(meters: list[dict[str, Any]]) -> relate.Connection:
    """Buildings, a plant and meters with one DayProfile per (day offset before _END, kWh)."""
    db = open_store(":memory:", schema=False)
    db.execute(
        "CREATE (:Building {id: 'B1', floor_area_m2: 1000.0}), (:Building {id: 'B2', floor_area_m2: 500.0}), "
        "(:Building {id: 'B3'}), (:CoolingPlant {id: 'P'})"
    ).consume()
    for meter in meters:
        db.execute(
            "MATCH (t {id: $target}) CREATE (m:Meter {id: $id, kind: $kind, unit: $unit})-[:METERS]->(t) "
            "WITH m UNWIND $days AS d "
            "CREATE (m)-[:HAS_DAY]->"
            "(:DayProfile {id: $id + '-' + toString(d.offset), day: d.day, kwh: d.kwh})",
            {
                "id": meter["id"],
                "target": meter["target"],
                "kind": meter.get("kind", "chilledwater"),
                "unit": meter.get("unit", "kWh_th"),
                "days": [
                    {"offset": offset, "day": _END - dt.timedelta(days=offset), "kwh": kwh}
                    for offset, kwh in meter["days"]
                ],
            },
        ).consume()
    return db


def _full_year(kwh: float, *, extra_before: int = 0) -> list[tuple[int, float]]:
    return [(offset, kwh) for offset in range(365 + extra_before)]


def _by_building(
    annual: Sequence[Mapping[str, Any]], kind: str = "chilledwater"
) -> dict[str, dict[str, Any]]:
    (entry,) = [e for e in annual if e["kind"] == kind]
    return {b["id"]: b for b in entry["buildings"]}


def test_a_full_year_on_the_building_gives_its_intensity() -> None:
    db = _store(
        [
            # 30 days before the window must not count.
            {"id": "M1", "target": "B1", "days": _full_year(10.0, extra_before=30)},
            {"id": "M1b", "target": "B1", "days": _full_year(2.0)},
            {"id": "MP", "target": "P", "days": _full_year(999.0)},
        ]
    )
    (entry,) = annual_building_energy(db)
    assert (entry["kind"], entry["unit"], entry["days"]) == ("chilledwater", "kWh_th", 365)
    assert (entry["start"], entry["end"]) == ("2025-01-01", "2025-12-31")
    b1 = _by_building([entry])["B1"]
    assert b1["meters"] == ["M1", "M1b"]
    assert b1["days"] == 365
    assert b1["kwh"] == pytest.approx(365 * 12.0)
    assert b1["kwh_per_m2"] == pytest.approx(365 * 12.0 / 1000.0)
    # The plant's meter is campus supply, not a building's use.
    assert set(_by_building([entry])) == {"B1"}


def test_a_part_year_or_a_missing_area_gives_no_intensity() -> None:
    gappy = [(offset, 5.0) for offset in range(365) if offset != 100]
    db = _store(
        [
            {"id": "M1", "target": "B1", "days": _full_year(10.0)},
            {"id": "M2", "target": "B2", "days": gappy},
            {"id": "M2b", "target": "B2", "days": _full_year(1.0)},
            {"id": "M3", "target": "B3", "days": _full_year(1.0)},
        ]
    )
    buildings = _by_building(annual_building_energy(db))
    # Every meter must cover a day for it to count as covered.
    assert (buildings["B2"]["days"], buildings["B2"]["kwh_per_m2"]) == (364, None)
    assert buildings["B2"]["kwh"] == pytest.approx(364 * 5.0 + 365 * 1.0)
    assert (buildings["B3"]["floor_area_m2"], buildings["B3"]["kwh_per_m2"]) == (None, None)
    assert buildings["B1"]["kwh_per_m2"] == pytest.approx(3.65)


def test_each_kind_has_its_own_window_and_unit() -> None:
    db = _store(
        [
            {"id": "C", "target": "B1", "days": _full_year(10.0)},
            # Electricity ends 10 days earlier: its window ends there too.
            {
                "id": "E",
                "target": "B1",
                "kind": "electricity",
                "unit": "kWh",
                "days": _full_year(4.0, extra_before=10)[10:],
            },
        ]
    )
    annual = {e["kind"]: e for e in annual_building_energy(db)}
    assert annual["electricity"]["unit"] == "kWh"
    assert annual["electricity"]["end"] == (_END - dt.timedelta(days=10)).isoformat()
    electricity = _by_building(list(annual.values()), "electricity")["B1"]
    assert electricity["kwh_per_m2"] == pytest.approx(365 * 4.0 / 1000.0)


def test_one_kind_in_two_units_is_refused() -> None:
    db = _store(
        [
            {"id": "M1", "target": "B1", "days": _full_year(1.0)},
            {"id": "M2", "target": "B2", "unit": "kWh", "days": _full_year(1.0)},
        ]
    )
    with pytest.raises(ExportError, match="more than one unit"):
        annual_building_energy(db)


def test_no_building_meters_gives_nothing() -> None:
    assert annual_building_energy(_store([{"id": "MP", "target": "P", "days": _full_year(1.0)}])) == []


@pytest.mark.skipif(not _CAMPUS.exists(), reason="the committed campus store is not present")
def test_campus_year_matches_the_hourly_meter_readings() -> None:
    """The campus figures equal a sum of the committed hourly readings over the same window.

    The hourly series (stores/timeseries/qa-doh-campus) is what the twin wrote beside the
    store; summing it is independent of the DayProfiles the exporter reads.
    """
    db = open_store(_CAMPUS, read_only=True)
    try:
        annual: list[dict[str, Any]] = [dict(e) for e in annual_building_energy(db)]
        areas = {
            str(row["id"]): float(row["area"])
            for row in db.execute("MATCH (b:Building) RETURN b.id AS id, b.floor_area_m2 AS area").fetchall()
        }
    finally:
        db.close()
    (chw,) = [e for e in annual if e["kind"] == "chilledwater"]
    assert chw["unit"] == "kWh_th"

    building_of = {
        str(r["stream_id"]): str(r["building"])
        for r in pd.read_csv(_CAMPUS_SERIES / "streams.csv").to_dict("records")
        # the building's own meter only: its air-handling units carry meters of the same kind
        if r["brick_class"] == "Building_Chilled_Water_Meter" and r["building"] in areas
    }
    hourly = pd.read_parquet(_CAMPUS_SERIES / "meters.parquet")
    readings = [
        (building_of[stream], stamp.tz_convert("Asia/Qatar").date(), float(value))
        for stream, stamp, value in zip(
            hourly["stream_id"].astype(str).tolist(),
            hourly["timestamp"].tolist(),
            hourly["value"].tolist(),
            strict=True,
        )
        if stream in building_of
    ]
    end = max(day for _, day, _ in readings)
    start = end - dt.timedelta(days=364)
    assert (chw["start"], chw["end"]) == (start.isoformat(), end.isoformat())
    expected = dict.fromkeys(areas, 0.0)
    for building, day, kwh in readings:
        if start <= day <= end:
            expected[building] += kwh

    exported = {b["id"]: b for b in chw["buildings"]}
    assert set(exported) == set(areas)
    for building, area in areas.items():
        assert exported[building]["days"] == 365
        assert exported[building]["kwh"] == pytest.approx(expected[building], rel=1e-6), building
        assert exported[building]["kwh_per_m2"] == pytest.approx(expected[building] / area, abs=0.01), (
            building
        )
