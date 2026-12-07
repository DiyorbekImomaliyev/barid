"""The explorer's recent hourly readings and the site calendar, from the committed campus store."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pandas as pd
import pytest
import relate

from barid.export import ExportError, ExportOptions, export_connection
from barid.export.graph import Budget, select_graph
from barid.export.hourly import (
    OCCUPANCY_SUFFIX,
    POINT_SUFFIXES,
    ROOM_SUFFIXES,
    WEATHER_SUFFIXES,
    hourly_readings,
    room_readings,
)
from barid.export.series import campus_calendar
from barid.store import open_store

_ROOT = Path(__file__).resolve().parents[2]
_CAMPUS = _ROOT / "stores" / "qa-doh-campus.rl"
_SERIES = _ROOT / "stores" / "timeseries" / "qa-doh-campus"
_HOTEL = _ROOT / "stores" / "qa-doh-hotel.rl"
_HOTEL_SERIES = _ROOT / "stores" / "timeseries" / "qa-doh-hotel"


@pytest.fixture(scope="module")
def campus() -> Iterator[relate.Connection]:
    db = open_store(_CAMPUS, read_only=True)
    yield db
    db.close()


def test_the_calendar_has_one_kind_per_day_ending_on_the_last_day(campus: relate.Connection) -> None:
    calendar = campus_calendar(campus, 365)
    days = [dt.date.fromisoformat(str(day)) for day, _ in calendar]
    assert len(days) == 365 == len(set(days))
    assert days == sorted(days) and (days[-1] - days[0]).days == 364
    last = campus.execute("MATCH (d:DayProfile) RETURN max(d.day) AS last").fetchall()[0]["last"]
    assert days[-1] == last
    assert {kind for _, kind in calendar} <= {"term", "break", "ramadan", "saturday", "closed"}


def test_hourly_readings_cover_the_last_days_and_equal_the_parquet(campus: relate.Connection) -> None:
    end = dt.date(2026, 10, 31)
    hourly = hourly_readings(campus, _SERIES, end, days=2)
    assert (hourly["start"], hourly["hours"], hourly["step"]) == ("2026-10-30T00:00:00+03:00", 48, "PT1H")
    streams = cast("dict[str, list[float | None]]", hourly["streams"])
    assert {"LH-M-CHW", "ENG-M-CHW", "ADM-M-CHW", "LIB-M-CHW"} <= set(streams)
    # The readings behind a finding's lanes: each air unit's own cooling meter and supply-air target, each
    # cooling station's chilled-water supply and return.
    lanes = {"ADM-AHU-1-M-CHW", "LIB-AHU-2-M-CHW", "LIB-AHU-1.SAT_SP", "ETS-LIB.CHWS_T", "ETS-LIB.CHWR_T"}
    assert lanes <= set(streams)
    # The weather the rooms and units are read against: the station's outdoor air temperature and humidity.
    assert {"WS-ERA5-DOHA.OAT", "WS-ERA5-DOHA.OA_RH"} <= set(streams)
    assert all(s.endswith((*POINT_SUFFIXES, *WEATHER_SUFFIXES)) or s.endswith("-M-CHW") for s in streams)
    assert all(len(values) == 48 for values in streams.values())
    assert all(v is not None for v in streams["WS-ERA5-DOHA.OAT"])

    points = pd.read_parquet(_SERIES / "points.parquet", filters=[("stream_id", "==", "LH-L1-Z4.ZN_T")])
    last_hour = points[points["timestamp"] == pd.Timestamp("2026-10-31T23:00:00+03:00")]
    reading = float(last_hour["value"].to_numpy()[0])
    assert streams["LH-L1-Z4.ZN_T"][-1] == pytest.approx(round(reading, 1))


def test_the_bundle_carries_hourly_json_only_with_the_streams(
    campus: relate.Connection, tmp_path: Path
) -> None:
    options = ExportOptions(timeseries=_SERIES, hourly_days=1, update_index=False)
    manifest = export_connection(
        campus, tmp_path / "with", dataset_id="c", source_name="c.rl", options=options
    )
    assert manifest["files"]["hourly"] == "hourly.json"
    hourly = json.loads((tmp_path / "with" / "hourly.json").read_text("utf-8"))
    assert hourly["hours"] == 24 and hourly["start"] == "2026-10-31T00:00:00+03:00"
    series = json.loads((tmp_path / "with" / "series.json").read_text("utf-8"))
    assert series["calendar"][-1] == ["2026-10-31", "saturday"]

    plain = export_connection(
        campus,
        tmp_path / "without",
        dataset_id="c",
        source_name="c.rl",
        options=ExportOptions(update_index=False),
    )
    assert "hourly" not in plain["files"]
    assert not (tmp_path / "without" / "hourly.json").exists()


def test_streams_must_be_beside_the_store(campus: relate.Connection, tmp_path: Path) -> None:
    with pytest.raises(ExportError, match=r"points\.parquet"):
        hourly_readings(campus, tmp_path, dt.date(2026, 10, 31))


def test_the_campus_has_no_guest_rooms_and_no_stays(campus: relate.Connection) -> None:
    assert room_readings(campus, _SERIES, dt.date(2026, 10, 31)) is None
    assert "room_stays" not in select_graph(campus, Budget()).tiers


def test_a_hotel_bundle_carries_its_rooms_last_days_and_only_their_stays() -> None:
    if not _HOTEL.exists() or not (_HOTEL_SERIES / "rooms.parquet").is_file():
        pytest.skip("hotel store not built")
    db = open_store(_HOTEL, read_only=True)
    try:
        rooms = room_readings(db, _HOTEL_SERIES, dt.date(2026, 10, 31), days=1)
        selection = select_graph(db, Budget())
    finally:
        db.close()
    assert rooms is not None and (rooms["start"], rooms["hours"]) == ("2026-10-31T00:00:00+03:00", 24)
    streams = cast("dict[str, list[float | None]]", rooms["streams"])
    kinds = (*ROOM_SUFFIXES, OCCUPANCY_SUFFIX)
    assert len(streams) == 900 and all(s.endswith(kinds) for s in streams), "300 rooms, three streams"
    # Occupancy is the share of the hour the room's sensor read occupied, carried forward between changes.
    occupied = [v for s, values in streams.items() if s.endswith(OCCUPANCY_SUFFIX) for v in values]
    assert all(v is not None and 0 <= v <= 1 for v in occupied) and 0 < sum(v or 0 for v in occupied) < len(
        occupied
    )
    events = pd.read_parquet(
        _HOTEL_SERIES / "room_events.parquet", filters=[("stream_id", "==", "HTL-R1001.OCC")]
    )
    before = events[events["timestamp"] < pd.Timestamp("2026-10-31T23:00:00+03:00")]
    in_hour = events[events["timestamp"] >= pd.Timestamp("2026-10-31T23:00:00+03:00")]
    if in_hour.empty:
        assert streams["HTL-Z1001.OCC"][-1] == pytest.approx(float(before["value"].to_numpy()[-1]))
    readings = pd.read_parquet(
        _HOTEL_SERIES / "rooms.parquet", filters=[("stream_id", "==", "HTL-Z1001.ZN_RH")]
    )
    last = readings[readings["timestamp"] == pd.Timestamp("2026-10-31T23:00:00+03:00")]
    assert streams["HTL-Z1001.ZN_RH"][-1] == pytest.approx(round(float(last["value"].to_numpy()[0]), 1))

    stays = [n for n in selection.nodes if "RoomStay" in n["labels"]]
    tier = selection.tiers["room_stays"]
    assert 0 < len(stays) == tier["exported"] < tier["total"]
    assert all(str(n["props"]["depart"]) > "2026-10-28" for n in stays), "only the last three days' stays"
