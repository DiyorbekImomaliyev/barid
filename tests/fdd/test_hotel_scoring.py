"""Scoring the hotel rules against planted faults: found or missed, time to detect, false alarms
per room-night or equipment-day, and precision."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

import pandas as pd

from barid.fdd.binding import Binding
from barid.fdd.config import FddConfig
from barid.fdd.engine import Detection, RunResult
from barid.fdd.episodes import Episode
from barid.fdd.hotel import Truth, evaluate_hotel, summarise_hotel
from barid.fdd.hotel_report import hotel_markdown
from barid.fdd.rules import rules_for

TZ = "Asia/Qatar"
STEP = pd.Timedelta(minutes=10)


def _at(text: str) -> pd.Timestamp:
    return pd.Timestamp(text, tz=TZ)


def _detection(
    rule_id: str, equipment: str, alarms: list[tuple[str, str]], judged: tuple[str, str]
) -> Detection:
    (rule,) = rules_for([rule_id])
    episodes = tuple(
        Episode(
            start=_at(a) - pd.Timedelta(hours=1),
            end=_at(z),
            detected_at=_at(a),
            minutes=60.0,
            excess=1.0,
            peak=1.0,
        )
        for a, z in alarms
    )
    index = pd.date_range(_at(judged[0]), _at(judged[1]), freq=STEP)
    return Detection(Binding(rule, equipment, {}), episodes, float(len(index) * 10), STEP, index)


def _truth(kind: str, start: str, end: str, entities: set[str], touched: Iterable[str] = ()) -> Truth:
    return Truth(
        id=kind.upper()[:2],
        kind=kind,
        title=kind,
        start=dt.date.fromisoformat(start),
        end=dt.date.fromisoformat(end),
        entities=frozenset(entities),
        touched=frozenset(touched),
        impact_kwh_th=1000.0,
    )


PMS = _truth("pms_link_down", "2026-09-06", "2026-09-07", {"Z1", "Z2"}, {"MAU-1"})
NIGHT_AIR = _truth("night_air_reduction_lost", "2025-10-12", "2026-02-26", {"MAU-1"})
WINDOW = ("2026-09-03 12:00", "2026-09-10 12:00")


def _evaluate(detections: list[Detection], truths: list[Truth]) -> dict[str, dict[str, object]]:
    result = RunResult(tuple(detections), (), ("ahu_fan_on_unoccupied",), None, None)
    evaluation = evaluate_hotel(result, truths, FddConfig(), tz=TZ)
    summary = summarise_hotel(evaluation, store="stores/hotel.rl", ground_truth="truth.json")
    assert "**missed**" in hotel_markdown(summary) or all(f["found"] for f in summary["faults"])
    return {f["id"]: f for f in summary["faults"]}


def test_a_found_fault_its_time_to_detect_false_alarms_and_precision() -> None:
    detections = [
        _detection("guest_room_unrented_setback", "Z1", [("2026-09-06 00:50", "2026-09-06 03:00")], WINDOW),
        _detection("guest_room_unrented_setback", "Z2", [("2026-09-07 01:00", "2026-09-07 02:00")], WINDOW),
        _detection("guest_room_unrented_setback", "Z3", [("2026-09-06 02:00", "2026-09-06 03:00")], WINDOW),
    ]
    scores = _evaluate(detections, [PMS])
    pms = scores["PM"]
    assert pms["found"] is True
    assert pms["hours_to_detect"] == 0.8
    # room-nights run noon to noon: 00:50 on the 6th belongs to the night of the 5th
    assert pms["alarmed_units"] == 2
    assert pms["active_units"] == 6  # Z1 and Z2, nights of the 5th, 6th and 7th
    assert pms["false_alarms"] == 1
    assert pms["precision"] == round(2 / 3, 3)
    assert pms["unit"] == "room-night"


def test_a_missed_fault_is_reported_as_missed() -> None:
    detections = [_detection("mau_reduction_lost", "MAU-1", [], ("2025-10-01 00:00", "2026-03-01 00:00"))]
    scores = _evaluate(detections, [NIGHT_AIR])
    night = scores["NI"]
    assert night["found"] is False
    assert night["hours_to_detect"] is None
    assert night["precision"] is None
    assert night["unit"] == "equipment-day"
    assert night["active_units"] == 138


def test_alarms_inside_another_fault_are_counted_and_explained() -> None:
    mau = _detection(
        "mau_reduction_lost",
        "MAU-1",
        [("2025-10-12 01:00", "2025-10-12 05:00"), ("2026-09-06 01:00", "2026-09-06 05:00")],
        ("2025-10-01 00:00", "2026-09-30 00:00"),
    )
    scores = _evaluate([mau], [NIGHT_AIR, PMS])
    night = scores["NI"]
    assert night["found"] is True
    assert night["hours_to_detect"] == 1.0
    assert night["false_alarms"] == 1
    # the alarm in September falls while the PMS fault loads the MAU's branch
    assert night["false_alarms_explained_by_another_fault"] == 1


def test_a_rule_with_no_planted_fault_counts_every_alarm_as_false() -> None:
    cold = _detection("zone_too_cold", "Z9", [("2026-09-06 10:00", "2026-09-06 12:00")], WINDOW)
    result = RunResult((cold,), (), (), None, None)
    evaluation = evaluate_hotel(result, [PMS], FddConfig(), tz=TZ)
    (other,) = evaluation.others
    assert (other.rule, other.units, other.entities) == ("zone_too_cold", 1, ("Z9",))
