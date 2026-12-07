"""kWh screening estimates on findings, their place in the graph, and the hotel build hook."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import relate

from barid.fdd import hooks
from barid.fdd.config import FddConfig
from barid.fdd.engine import FaultRecord, fault_records, run_rules
from barid.fdd.episodes import Episode, FaultCase
from barid.fdd.estimate import (
    PEER_MIN,
    _compare,  # pyright: ignore[reportPrivateUsage]
    _GuestRooms,  # pyright: ignore[reportPrivateUsage]
    _Riser,  # pyright: ignore[reportPrivateUsage]
    _RuleSpells,  # pyright: ignore[reportPrivateUsage]
    estimate_case,
    fan_coil_cooling,
    with_beyond_record_estimates,
    with_estimates,
    with_unscheduled_cooling,
)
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


def test_a_case_past_its_units_daily_record_is_screened_on_the_units_own_meter() -> None:
    """A schedule fault names no meter, and the saving estimator compares daily totals; a case that
    began after the last one the store holds (a live night) is screened on the unit's own meter
    instead, while a case inside the record, or on a unit with no meter, is left alone."""
    db = relate.connect(":memory:")
    db.execute(
        "CREATE (u:AHU:Addressable {id: 'A1'})"
        "<-[:METERS]-(m:Meter {id: 'A1-M', stream_id: 'A1-M', unit: 'kWh_th'}), "
        "(m)-[:HAS_DAY]->(:DayProfile {day: date('2026-02-05'), kwh: 1.0}), (:AHU:Addressable {id: 'A2'})"
    ).consume()
    start = pd.Timestamp("2026-02-10 00:00", tz=TZ)
    source = FrameSource(pd.DataFrame({"A1-M": _meter(30.0, start)}), tz=TZ)
    past = _record(start, 24, meter=None)
    earlier = replace(past.case.episodes[0], start=start - pd.Timedelta(days=6))
    inside = replace(past, case=FaultCase((earlier,)))
    other = replace(past, equipment_id="A2")
    screened, kept, alone = with_beyond_record_estimates(db, [past, inside, other], source, TZ)
    assert screened.estimate is not None and screened.estimate.kwh == 720.0
    assert screened.estimate.meter == "A1-M" and screened.meter is None, "no meter edge is added"
    assert kept.estimate is None and alone.estimate is None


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


def test_a_teaching_zone_case_counts_the_cooling_of_its_hours_with_no_class(
    campus: relate.Connection, frame_factory: Frame
) -> None:
    campus.execute(
        "MATCH (a:AHU {id: 'A1'}), (z1:Zone {id: 'Z1'}), (z2:Zone {id: 'Z2'}) "
        "SET z1.area_m2 = 100.0, z2.area_m2 = 300.0 "
        "CREATE (:Meter {id: 'A1-M-CHW', stream_id: 'M1', kind: 'chilledwater', unit: 'kWh_th'})"
        "-[:METERS]->(a)"
    ).consume()
    frame = frame_factory()
    frame["z1_temp"] = 20.0
    rules = rules_for(["zone_overcooled_unscheduled", "zone_too_cold"])
    result = run_rules(campus, FrameSource(frame), CONFIG, rules=rules)
    hours = pd.date_range(frame.index[0].floor("h"), frame.index[-1], freq="h")
    meter = FrameSource(pd.DataFrame({"M1": pd.Series(10.0, index=hours)}), tz=TZ)
    records = with_unscheduled_cooling(
        campus, fault_records(result, CONFIG), result, meter, config=CONFIG, tz=TZ
    )
    cases = {r.rule.id: r for r in records if r.equipment_id == "Z1"}
    assert set(cases) == {"zone_overcooled_unscheduled", "zone_too_cold"}
    for record in cases.values():
        cooling = record.cooling
        assert cooling is not None and cooling.meter == "A1-M-CHW" and cooling.share == 0.25
        assert cooling.hours > 0 and cooling.kwh == cooling.hours * 10.0 * 0.25
    cold = cases["zone_too_cold"]
    flagged = {
        h for e in cold.case.episodes for h in pd.date_range(e.start.floor("h"), e.end.floor("h"), freq="h")
    }
    assert cold.cooling is not None and cold.cooling.hours < len(flagged), "C1's class hours are left out"
    write_run(campus, result, records, CONFIG)
    rows = campus.execute(
        "MATCH (f:Fault) RETURN f.rule_id AS rule, f.unscheduled_cooling_kwh AS kwh, "
        "f.unscheduled_cooling_meter AS meter ORDER BY rule"
    ).fetchall()
    assert [(r["rule"], r["meter"]) for r in rows] == [
        ("zone_overcooled_unscheduled", "A1-M-CHW"),
        ("zone_too_cold", "A1-M-CHW"),
    ]


def test_a_zone_case_gets_no_cooling_without_a_metered_unit(
    campus: relate.Connection, frame_factory: Frame
) -> None:
    frame = frame_factory()
    frame["z1_temp"] = 20.0
    result = run_rules(campus, FrameSource(frame), CONFIG, rules=rules_for(["zone_too_cold"]))
    records = fault_records(result, CONFIG)
    assert records
    found = with_unscheduled_cooling(campus, records, result, FrameSource(frame), config=CONFIG, tz=TZ)
    assert all(r.cooling is None for r in found), "no timetable binding and no meter: nothing to count"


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


def test_a_guest_room_is_sized_from_its_fan_coil_valve_and_rating_over_the_flagged_time() -> None:
    (rule,) = rules_for(["guest_room_rented_setback"])
    start = pd.Timestamp("2026-08-10 10:30", tz=TZ)
    episode = Episode(start=start, end=start, detected_at=start, minutes=60.0, excess=1.0, peak=1.0)
    record = FaultRecord(rule, "HTL-Z1001", FaultCase((episode,)), 0.5, "medium", "open")
    index = pd.date_range("2026-08-10 09:00", periods=4, freq="h", tz=TZ)
    valve = pd.Series([80.0, 50.0, 100.0, 80.0], index=index)
    cooling = fan_coil_cooling(record, valve, capacity_kw=2.0, fan_coil="HTL-Z1001-FCU")
    assert cooling is not None
    # Half of 10:00 at 50 % and half of 11:00 at 100 %, of 2 kW: 0.5 + 1.0 kWh_th over one hour.
    assert (cooling.kwh, cooling.hours, cooling.capacity_kw) == (1.5, 1.0, 2.0)
    assert fan_coil_cooling(record, valve[:1], capacity_kw=2.0, fan_coil="HTL-Z1001-FCU") is None


def _rooms_and_spells(peers: int) -> tuple[_GuestRooms, _RuleSpells]:
    """Room 0 held at its set point from 02:00 to 04:00 with the guest out; ``peers`` rooms on other
    floors set back over the same hours and cooled down again at 05:00; one more set back later."""
    hours = pd.date_range("2026-08-10 00:00", periods=12, freq="h", tz=TZ)
    n = peers + 2
    cooling = np.ones((12, n))
    cooling[2:5, 0] = 2.0
    cooling[2:5, 1 : peers + 1] = 0.5
    cooling[5, 1 : peers + 1] = 2.0
    state = np.zeros((12, n), dtype=bool)
    state[2:5, : peers + 1] = True
    state[6:9, n - 1] = True
    flagged = np.zeros((12, n), dtype=bool)
    flagged[2:5, 0] = True
    rooms = _GuestRooms(
        zones=[f"Z{j}" for j in range(n)],
        floors=[f"L{j}" for j in range(n)],
        kinds=[("standard", False)] * n,
        risers=["R"] * n,
        kw=np.ones(n),
        cooling=cooling,
        hours=pd.DatetimeIndex(hours),
        doors=[None] * n,
    )
    starts: dict[int, list[tuple[int, int]]] = {2: [(j, 4) for j in range(1, peers + 1)], 6: [(n - 1, 8)]}
    return rooms, _RuleSpells(state, flagged, starts)


def _room_record() -> FaultRecord:
    (rule,) = rules_for(["guest_room_rented_setback"])
    start = pd.Timestamp("2026-08-10 02:00", tz=TZ)
    episode = Episode(start=start, end=start, detected_at=start, minutes=180.0, excess=1.0, peak=1.0)
    return FaultRecord(rule, "Z0", FaultCase((episode,)), 0.5, "medium", "open")


def test_a_guest_room_is_compared_with_rooms_set_back_over_the_same_hours_and_their_recovery() -> None:
    rooms, spells = _rooms_and_spells(peers=3)
    compared = _compare(_room_record(), 0, rooms, spells, _Riser(0.8, "R-M-CHW"))
    # 02:00-08:00: the room used 2+2+2+1+1+1+1 = 10, its peers 0.5x3, 2.0 cooling back down at 05:00,
    # then 1+1+1 = 6.5. The 3.5 more, scaled by the riser meter's 0.8, is 2.8; without the hour
    # the peers spent cooling back down it would have read 3.6.
    assert (compared.kwh, compared.low_kwh, compared.high_kwh) == (2.8, 2.8, 2.8)
    assert (compared.spells, compared.compared, compared.peers) == (1, 1, 3)
    assert (compared.calibration, compared.meter, compared.alike) == (0.8, "R-M-CHW", "same type and side")


def test_a_spell_with_too_few_peers_states_no_number() -> None:
    rooms, spells = _rooms_and_spells(peers=PEER_MIN - 1)
    compared = _compare(_room_record(), 0, rooms, spells, None)
    assert compared.kwh is None and compared.low_kwh is None and compared.high_kwh is None
    assert (compared.spells, compared.compared, compared.calibration) == (1, 0, None)
