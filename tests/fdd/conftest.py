"""Shared fixtures: a tiny campus-like graph and healthy one-minute AHU telemetry.

The graph has one district-cooling ETS feeding one AHU, two VAV boxes, two zones with one
timetabled room each, and the calendar events the context rules read. The telemetry is a
well-behaved AHU in Doha; tests plant one fault at a time by editing a column.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import relate

from barid.store import open_store

TZ = "Asia/Qatar"

GRAPH = """
CREATE (site:Site {id: 'S', tz: 'Asia/Qatar'}),
       (b:Building {id: 'B'}), (f:Floor {id: 'F', level: 1}),
       (z1:Zone {id: 'Z1', setpoint_c: 23.0}), (z2:Zone {id: 'Z2', setpoint_c: 23.0}),
       (r1:Room {id: 'R1', brick_class: 'rec:Classroom'}), (r2:Room {id: 'R2', use: 'classroom'}),
       (r3:Room {id: 'R3', use: 'office'}),
       (c1:Course {id: 'C1'}),
       (ets:ETS {id: 'E1', design_delta_t_c: 8.0}),
       (ahu:AHU {id: 'A1', min_oa_damper: 0.1, min_oa_fraction: 0.15}),
       (v1:VAV {id: 'V1'}), (v2:VAV {id: 'V2'}),
       (ram:Event {id: 'EV-RAMADAN', kind: 'ramadan',
                   start: datetime('2026-02-18T00:00:00+03:00[Asia/Qatar]'),
                   end: datetime('2026-03-20T00:00:00+03:00[Asia/Qatar]'),
                   work_start_min: 540, work_end_min: 840}),
       (hol:Event {id: 'EV-NATIONAL-DAY', kind: 'public_holiday',
                   start: date('2026-12-18'), end: date('2026-12-19')})
CREATE (b)-[:LOCATED_AT]->(site), (b)-[:HAS_FLOOR]->(f), (f)-[:HAS_ZONE]->(z1), (f)-[:HAS_ZONE]->(z2),
       (z1)-[:HAS_ROOM]->(r1), (z2)-[:HAS_ROOM]->(r2),
       (z3:Zone {id: 'Z3', setpoint_c: 23.0})-[:HAS_ROOM]->(r3),
       (c1)-[:SCHEDULED_IN {dow: 1, start_min: 480, end_min: 600}]->(r1),
       (ets)-[:SERVES_BUILDING]->(b), (ets)-[:CHW_SUPPLIES]->(ahu),
       (ahu)-[:FEEDS]->(v1), (ahu)-[:FEEDS]->(v2), (v1)-[:SERVES]->(z1), (v2)-[:SERVES]->(z2),
       (ram)-[:AFFECTS]->(site), (hol)-[:AFFECTS]->(site)
WITH ahu, z1, z2, z3, v1, ets
UNWIND [
  ['sat', 'Supply_Air_Temperature_Sensor', null, ahu],
  ['sat_sp', 'Supply_Air_Temperature_Setpoint', null, ahu],
  ['mat', 'Mixed_Air_Temperature_Sensor', null, ahu],
  ['rat', 'Return_Air_Temperature_Sensor', null, ahu],
  ['oat', 'Outside_Air_Temperature_Sensor', null, ahu],
  ['fan', 'Fan_On_Off_Status', 'Supply_Fan', ahu],
  ['rfan', 'Fan_On_Off_Status', 'Return_Fan', ahu],
  ['occ', 'Occupancy_Status', null, ahu],
  ['ccv_cmd', 'Valve_Position_Command', 'Chilled_Water_Coil', ahu],
  ['ccv_pos', 'Valve_Position_Sensor', 'Chilled_Water_Coil', ahu],
  ['oad_cmd', 'Damper_Position_Command', 'Outside_Damper', ahu],
  ['oad_pos', 'Damper_Position_Sensor', 'Outside_Damper', ahu],
  ['z1_temp', 'Zone_Air_Temperature_Sensor', null, z1],
  ['z2_temp', 'Zone_Air_Temperature_Sensor', null, z2],
  ['z3_temp', 'Zone_Air_Temperature_Sensor', null, z3],
  ['v1_cmd', 'Damper_Position_Command', null, v1],
  ['v1_pos', 'Damper_Position_Sensor', null, v1],
  ['chws', 'Chilled_Water_Supply_Temperature_Sensor', null, ets],
  ['chwr', 'Chilled_Water_Return_Temperature_Sensor', null, ets],
  ['chw_flow', 'Chilled_Water_Flow_Sensor', null, ets]
] AS p
WITH p, p[3] AS owner
CREATE (:Point {id: 'P-' + p[0], stream_id: p[0], brick_class: p[1], part_class: p[2]})-[:POINT_OF]->(owner)
"""

UNRELIABLE = """
MATCH (ahu:AHU {id: 'A1'})
CREATE (:Point {id: 'P-sat-bad', stream_id: 'sat_bad', brick_class: 'Supply_Air_Temperature_Sensor',
                quality: 'unreliable'})-[:POINT_OF]->(ahu)
"""


@pytest.fixture
def campus() -> relate.Connection:
    """An in-memory store holding the fixture campus graph (schema applied)."""
    db = open_store(":memory:")
    db.execute(GRAPH).consume()
    db.execute(UNRELIABLE).consume()
    return db


def healthy_frame(start: str = "2026-01-05 06:00", hours: float = 10.0) -> pd.DataFrame:
    """One-minute telemetry of a healthy AHU in mechanical cooling at minimum outdoor air.

    2026-01-05 is a Monday, so the default window overlaps C1's 08:00-10:00 class in R1.
    """
    index = pd.date_range(start, periods=int(hours * 60), freq="min", tz=TZ)
    n = len(index)
    wobble = 0.2 * np.sin(np.arange(n) / 30.0)
    frame = pd.DataFrame(
        {
            "sat": 13.0 + wobble,
            "sat_sp": np.full(n, 13.0),
            "mat": 25.0 + wobble,
            "rat": np.full(n, 24.0),
            "oat": np.full(n, 34.0),
            "fan": np.ones(n),
            "rfan": np.ones(n),
            "occ": np.ones(n),
            "ccv_cmd": np.full(n, 0.6),
            "ccv_pos": np.full(n, 0.6),
            "oad_cmd": np.full(n, 0.1),
            "oad_pos": np.full(n, 0.1),
            "z1_temp": np.full(n, 23.2),
            "z2_temp": np.full(n, 23.4),
            "v1_cmd": np.full(n, 0.5),
            "v1_pos": np.full(n, 0.5),
            "chws": np.full(n, 5.5),
            "chwr": np.full(n, 13.5),
            "chw_flow": np.full(n, 40.0),
            "sat_bad": np.full(n, 99.0),
        },
        index=index,
    )
    frame["mat"] = frame["rat"] + 0.1 * (frame["oat"] - frame["rat"]) + wobble
    return frame


@pytest.fixture
def frame_factory() -> Callable[..., pd.DataFrame]:
    return healthy_frame


@pytest.fixture
def campus_folder(tmp_path: Path) -> Path:
    """The fixture campus as a closed folder store on disk, for commands that open stores by path."""
    path = tmp_path / "campus"
    db = open_store(path)
    db.execute(GRAPH).consume()
    db.close()
    return path


def _write_long_parquet(frame: pd.DataFrame, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    long = frame.rename_axis("timestamp").reset_index().melt(id_vars="timestamp", var_name="stream_id")
    path = directory / "part-0.parquet"
    long.to_parquet(path)
    return path


@pytest.fixture
def long_parquet() -> Callable[[pd.DataFrame, Path], Path]:
    """Writes a wide frame as the long ``timestamp, stream_id, value`` Parquet a store's series use."""
    return _write_long_parquet
