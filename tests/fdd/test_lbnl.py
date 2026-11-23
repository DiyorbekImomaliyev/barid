"""The LBNL mapper: Brick Turtle to Barid graph, point quality, and reading the CSVs."""

from __future__ import annotations

from pathlib import Path

import pytest

from barid.fdd.binding import bind, rule_queries
from barid.fdd.lbnl import BUILDING_ID, LBNL_TZ, SDAHU_DIR, TTL_ZIP, build_lbnl_graph, read_scenario, ttl_text
from barid.fdd.rules import REGISTRY
from barid.store import open_store

TTL = """
@prefix bldg: <bldg-59#> .
@prefix brick: <https://brickschema.org/schema/Brick#> .
bldg:AHU a brick:AHU ;
    brick:feeds bldg:Zone_1, bldg:Zone_2 ;
    brick:hasPart bldg:Cooling_Coil, bldg:Supply_Air_Fan ;
    brick:hasPoint bldg:SA_TEMP, bldg:SA_TEMPSPT, bldg:SA_SP, bldg:SYS_CTL .
bldg:Cooling_Coil a brick:Chilled_Water_Coil ; brick:hasPoint bldg:CHWC_VLV, bldg:CHWC_VLV_DM .
bldg:Supply_Air_Fan a brick:Fan ; brick:hasPoint bldg:SF_SPD_DM .
bldg:SA_TEMP a brick:Supply_Air_Temperature_Sensor .
bldg:SA_TEMPSPT a brick:Supply_Air_Temperature_Setpoint .
bldg:SA_SP a brick:Supply_Air_Static_Pressure_Sensor .
bldg:SYS_CTL a brick:Occupancy_Status .
bldg:CHWC_VLV a brick:Valve_Position_Sensor .
bldg:CHWC_VLV_DM a brick:Valve_Position_Command .
bldg:SF_SPD_DM a brick:Fan_On_Off_Status .
bldg:Zone_1 a brick:HVAC_Zone ; brick:hasPoint bldg:ZONE_TEMP_1 .
bldg:Zone_2 a brick:HVAC_Zone ; brick:hasPoint bldg:ZONE_TEMP_2 .
bldg:ZONE_TEMP_1 a brick:Zone_Air_Temperature_Sensor .
bldg:ZONE_TEMP_2 a brick:Zone_Air_Temperature_Sensor .
"""


def _bound(include_non_basic: bool) -> dict[str, dict[str, str]]:
    db = open_store(":memory:")
    build_lbnl_graph(db, TTL, include_non_basic=include_non_basic)
    return {f"{b.rule.id}@{b.equipment_id}": dict(b.roles) for b in bind(db, REGISTRY, rule_queries())}


def test_graph_from_turtle() -> None:
    db = open_store(":memory:")
    assert build_lbnl_graph(db, TTL) == {"zones": 2, "points": 9}
    chain = db.execute(
        """
        MATCH (:Chiller)-[:CHW_SUPPLIES]->(:AHU)-[:FEEDS]->(v:VAV)-[:SERVES]->(z:Zone)
              <-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)
        RETURN b.simulated AS simulated, b.licence AS licence, count(z) AS zones,
               collect(v.source)[0] AS source
        """
    ).single()
    assert dict(chain) == {"simulated": True, "licence": "CC-BY-4.0", "zones": 2, "source": "inventory"}
    point = db.execute(
        "MATCH (p:Point {stream_id: 'SF_SPD_DM'})-[:POINT_OF]->(a:AHU) RETURN p.part AS part, "
        "p.part_class AS cls, p.brick_class AS brick"
    ).single()
    assert dict(point) == {"part": "Supply_Air_Fan", "cls": "Supply_Fan", "brick": "Fan_On_Off_Status"}
    pressure = db.execute("MATCH (p:Point {stream_id: 'SA_SP'}) RETURN p.quality AS q").single()
    assert pressure["q"] == "unreliable"
    zone = db.execute(
        f"MATCH (z:Zone {{id: '{BUILDING_ID}:Zone_2'}}) RETURN z.heating_setpoint_c AS h"
    ).single()
    assert zone["h"] == pytest.approx(21.1)


def test_basic_points_only_drops_feedback_rules() -> None:
    full, basic = _bound(True), _bound(False)
    key = f"ahu_cooling_valve_not_closing@{BUILDING_ID}:AHU"
    assert full[key] == {
        "ccv_cmd": "CHWC_VLV_DM",
        "ccv_pos": "CHWC_VLV",
        "fan": "SF_SPD_DM",
        "occ": "SYS_CTL",
    }
    assert key not in basic
    assert f"ahu_sat_high_cooling_saturated@{BUILDING_ID}:AHU" in basic
    assert f"zone_too_cold@{BUILDING_ID}:Zone_1" in basic
    assert all("SA_SP" not in roles.values() for roles in full.values())


def test_read_scenario_converts_units_and_zone(tmp_path: Path) -> None:
    path = tmp_path / "x.csv"
    path.write_text(
        "Datetime,SA_TEMP,SF_SPD_DM,SA_SP\n2018-01-01 08:00:00,55.4,1,1.5\n2018-01-01 08:01:00,32,0,1.5\n"
    )
    frame = read_scenario(path, ["SA_TEMP", "SF_SPD_DM"], si=True)
    assert frame.columns.tolist() == ["SA_TEMP", "SF_SPD_DM"]
    assert frame["SA_TEMP"].tolist() == pytest.approx([13.0, 0.0])
    assert read_scenario(path, ["SA_TEMP"])["SA_TEMP"].tolist() == pytest.approx([55.4, 32.0])
    assert frame.index[0].utcoffset().total_seconds() == -6 * 3600
    assert frame.index.tz == LBNL_TZ


@pytest.mark.data
@pytest.mark.skipif(not (SDAHU_DIR / TTL_ZIP).exists(), reason="LBNL SDAHU not downloaded")
def test_real_turtle() -> None:
    db = open_store(":memory:")
    assert build_lbnl_graph(db, ttl_text()) == {"zones": 5, "points": 30}
    assert build_lbnl_graph(open_store(":memory:"), ttl_text(), include_non_basic=False)["points"] == 19
