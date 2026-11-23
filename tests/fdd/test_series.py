"""Series sources hand rules a regular, zone-aware frame, whatever the storage looks like."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from barid.fdd.series import FrameSource, MissingStreamError, ParquetSource, regularise, to_si


def test_regularise_fills_gaps_and_drops_duplicates() -> None:
    stamps = pd.DatetimeIndex(
        ["2026-01-01 00:00", "2026-01-01 00:01", "2026-01-01 00:01", "2026-01-01 00:02", "2026-01-01 00:05"]
    )
    frame = regularise(pd.DataFrame({"a": [1.0, 2.0, 9.0, 3.0, 6.0]}, index=stamps), "Asia/Qatar")
    assert len(frame) == 6
    assert str(frame.index.tz) == "Asia/Qatar"
    assert frame["a"].iloc[1] == 2.0
    assert frame["a"].isna().sum() == 2


def test_regularise_keeps_an_aware_zone_and_needs_one_for_naive_stamps() -> None:
    aware = pd.DataFrame({"a": [1.0]}, index=pd.DatetimeIndex(["2026-01-01"]).tz_localize("UTC"))
    assert str(regularise(aware).index.tz) == "UTC"
    with pytest.raises(ValueError, match="time zone"):
        regularise(pd.DataFrame({"a": [1.0]}, index=pd.DatetimeIndex(["2026-01-01"])))


def test_frame_source_reports_missing_streams() -> None:
    index = pd.date_range("2026-01-01", periods=3, freq="min", tz="UTC")
    source = FrameSource(pd.DataFrame({"a": [1.0, 2.0, 3.0]}, index=index))
    assert source.load(["a", "a"]).columns.tolist() == ["a"]
    with pytest.raises(MissingStreamError):
        source.load(["b"])


def test_parquet_source_pivots_long_files(tmp_path: Path) -> None:
    stamps = pd.date_range("2026-01-01", periods=4, freq="15min")
    long = pd.DataFrame(
        {
            "timestamp": np.concatenate([stamps, stamps]),
            "stream_id": ["sat"] * 4 + ["fan"] * 4,
            "value": [13.0, 13.5, 14.0, 14.5, 1, 1, 0, 0],
        }
    )
    (tmp_path / "ahu").mkdir()
    long.to_parquet(tmp_path / "ahu" / "part-0.parquet")
    source = ParquetSource(tmp_path)
    frame = source.load(["sat", "fan"])
    assert frame.shape == (4, 2)
    assert str(frame.index.tz) == "Asia/Qatar"
    assert frame["fan"].tolist() == [1.0, 1.0, 0.0, 0.0]
    with pytest.raises(FileNotFoundError):
        ParquetSource(tmp_path / "empty").load(["sat"])


def test_to_si_converts_percent_and_fahrenheit() -> None:
    frame = pd.DataFrame({"v": [50.0], "t": [212.0], "x": [3.0]})
    out = to_si(frame, {"v": "%", "t": "degF", "x": "kW"})
    assert out.iloc[0].tolist() == pytest.approx([0.5, 100.0, 3.0])
    assert frame["v"].iloc[0] == 50.0
