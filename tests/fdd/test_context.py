"""Timetable and calendar masks, and reading Relate temporal values."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import pandas as pd

from barid.fdd.context import local_index, scheduled_mask, to_timestamp, window_mask
from barid.store import open_store

TZ = "Asia/Qatar"


def test_scheduled_mask_with_precool() -> None:
    index = pd.date_range("2026-01-05 07:00", periods=4, freq="30min", tz=TZ)
    slots = [{"dow": 1, "start_min": 480, "end_min": 540}]
    assert scheduled_mask(index, slots).tolist() == [False, False, True, True]
    assert scheduled_mask(index, slots, precool_min=30).tolist() == [False, True, True, True]
    assert scheduled_mask(index[:0], slots).tolist() == []


def test_window_mask_is_half_open() -> None:
    index = pd.date_range("2026-01-01", periods=3, freq="D", tz=TZ)
    windows = [(index[0], index[1])]
    assert window_mask(index, windows).tolist() == [True, False, False]


def test_local_index_localises_naive_and_converts_aware() -> None:
    naive = pd.DatetimeIndex(["2026-01-01 08:00"])
    assert local_index(naive, TZ)[0].hour == 8
    utc = naive.tz_localize("UTC")
    assert local_index(utc, TZ)[0].hour == 11


@dataclass
class _TemporalLike:
    text: str


def test_to_timestamp_accepts_every_shape_relate_returns() -> None:
    expected = pd.Timestamp("2026-03-01 08:00", tz=TZ)
    assert to_timestamp(_TemporalLike("2026-03-01T08:00+03:00[Asia/Qatar]"), TZ) == expected
    assert to_timestamp("2026-03-01T05:00:00Z", TZ) == expected
    assert to_timestamp(dt.datetime(2026, 3, 1, 8, 0), TZ) == expected
    assert to_timestamp(dt.date(2026, 3, 1), TZ) == pd.Timestamp("2026-03-01", tz=TZ)
    assert to_timestamp(expected, "UTC").hour == 5
    assert to_timestamp(_TemporalLike("2026-03-01T08:00[Asia/Qatar]"), TZ) == expected


def test_round_trip_through_relate() -> None:
    db = open_store(":memory:", schema=False)
    value = db.execute("RETURN datetime('2026-03-01T08:00:00+03:00[Asia/Qatar]') AS t").single()["t"]
    assert to_timestamp(value, TZ) == pd.Timestamp("2026-03-01 08:00", tz=TZ)
