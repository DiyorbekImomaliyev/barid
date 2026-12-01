"""kWh screening estimates on findings, their place in the graph, and the hotel build hook."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import relate

from barid.fdd import hooks
from barid.fdd.config import FddConfig
from barid.fdd.engine import FaultRecord, fault_records, run_rules
from barid.fdd.episodes import Episode, FaultCase
from barid.fdd.estimate import estimate_case, with_estimates
from barid.fdd.rules import rules_for
from barid.fdd.series import FrameSource
from barid.fdd.writer import write_run
from barid.paths import BuildContext

TZ = "Asia/Qatar"
CONFIG = FddConfig()
Frame = Callable[..., pd.DataFrame]


def _record(start: pd.Timestamp, hours: int, meter: str | None = "M1") -> FaultRecord:
    (rule,) = rules_for(["ahu_simultaneous_heating_cooling"])
    end = start + pd.Timedelta(hours=hours - 1)
    episode = Episode(
        start=start,
        end=end,
        detected_at=start + pd.Timedelta(hours=1),
        minutes=60.0 * hours,
        excess=0.3,
        peak=0.3,
    )
    return FaultRecord(rule, "A1", FaultCase((episode,)), 0.5, "medium", "open", meter=meter)


def _meter(extra: float, start: pd.Timestamp) -> pd.Series:
    index = pd.date_range("2026-01-01", periods=24 * 60, freq="h", tz=TZ)
    hour = pd.Series(index.hour, index=index)
    return pd.Series(100.0 + hour, index=index) + pd.Series(index >= start, index=index) * extra


def test_the_estimate_is_the_metered_use_above_the_same_hours_before_the_case() -> None:
    start = pd.Timestamp("2026-02-10 00:00", tz=TZ)
    estimate = estimate_case(_record(start, 48), _meter(30.0, start), TZ)
    assert estimate is not None
    assert (estimate.kwh, estimate.low_kwh, estimate.high_kwh, estimate.hours) == (1440.0, 1440.0, 1440.0, 48)
    assert estimate.method.startswith("screening estimate on simulated data")
    assert estimate_case(_record(start, 48, meter=None), _meter(30.0, start), TZ) is None


def test_an_estimate_never_goes_below_zero_and_a_missing_meter_gives_none() -> None:
    start = pd.Timestamp("2026-02-10 00:00", tz=TZ)
    below = estimate_case(_record(start, 24), _meter(-20.0, start), TZ)
    assert below is not None and below.kwh == 0.0
    source = FrameSource(pd.DataFrame({"M1": _meter(30.0, start)}), tz=TZ)
    (found, missing) = with_estimates([_record(start, 24), _record(start, 24, meter="M2")], source, TZ)
    assert found.estimate is not None and found.estimate.kwh == 720.0
    assert missing.estimate is None


def test_findings_carry_their_estimate_in_the_graph(campus: relate.Connection, frame_factory: Frame) -> None:
    frame = frame_factory()
    late = frame.index >= frame.index[0] + pd.Timedelta(hours=1)
    frame.loc[late, "ccv_cmd"] = 1.0
    frame.loc[late, "sat"] = frame["sat_sp"] + 3.5
    rules = rules_for(["ahu_sat_high_cooling_saturated"])
    result = run_rules(campus, FrameSource(frame), CONFIG, rules=rules)
    records = [replace(r, meter="M1") for r in fault_records(result, CONFIG)]
    first = pd.Timestamp(frame.index[0]).tz_convert(TZ)
    meter = pd.date_range(first - pd.Timedelta(days=30), first + pd.Timedelta(hours=12), freq="h")
    use = pd.Series(50.0, index=meter).where(meter < first.floor("h"), 80.0)
    records = with_estimates(records, FrameSource(pd.DataFrame({"M1": use}), tz=TZ), TZ)
    write_run(campus, result, records, CONFIG)
    row = campus.execute(
        "MATCH (f:Fault) RETURN f.estimate_kwh AS kwh, f.estimate_meter AS meter, f.note AS note"
    ).single()
    assert row["kwh"] > 0 and row["meter"] == "M1"
    assert "Estimated" in row["note"] and "kWh_th" in row["note"]
    floor = campus.execute("MATCH (r:Rule) RETURN r.id AS id, r.safety_floor AS floor").fetchall()
    assert {r["id"]: r["floor"] for r in floor} == {"ahu_sat_high_cooling_saturated": False}


def test_the_hotel_build_hook_runs_the_rules_weather_aware(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(hooks, "fdd_run", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(hooks, "count_rows", lambda _store, _query: 7)
    ctx = BuildContext(store_id="qa-doh-hotel", root=tmp_path, work_dir=tmp_path / "w.rl", data_dir=tmp_path)
    assert hooks.detect_hotel_faults(ctx) == {"Fault": 7}
    assert calls == [
        {
            "store": tmp_path / "w.rl",
            "series": tmp_path / "stores" / "timeseries" / "qa-doh-hotel",
            "weather_aware": True,
        }
    ]
