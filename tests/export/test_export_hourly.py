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
from barid.export.hourly import POINT_SUFFIXES, hourly_readings
from barid.export.series import campus_calendar
from barid.store import open_store

_ROOT = Path(__file__).resolve().parents[2]
_CAMPUS = _ROOT / "stores" / "qa-doh-campus.rl"
_SERIES = _ROOT / "stores" / "timeseries" / "qa-doh-campus"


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
    assert all(s.endswith(POINT_SUFFIXES) or s.endswith("-M-CHW") for s in streams)
    assert all(len(values) == 48 for values in streams.values())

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
