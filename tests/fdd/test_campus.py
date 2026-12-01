"""Scoring against planted faults, on the fixture campus; the real twin run is checked once."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import relate
from typer.testing import CliRunner

from barid.fdd.campus import evaluate_campus, summarise_campus
from barid.fdd.campus_report import campus_markdown, write_campus_reports
from barid.fdd.cli import CAMPUS_SCENARIO, CAMPUS_STORE, REPO_ROOT, app
from barid.fdd.config import FddConfig
from barid.fdd.engine import fault_records, run_rules
from barid.fdd.series import FrameSource, ParquetSource
from barid.fdd.writer import iso_datetime
from barid.store import open_store
from barid.twin.scenario import Scenario

Frame = Callable[..., pd.DataFrame]
TZ = "Asia/Qatar"


def _planted(sid: str, kind: str, start: str, end: str, **params: Any) -> Scenario:
    return Scenario(
        id=sid,
        kind=kind,
        title=f"{kind} on A1",
        description="test",
        building="B",
        entities={"equipment": ("A1", "V1")},
        start=dt.date.fromisoformat(start),
        end=dt.date.fromisoformat(end),
        params=params,
        evidence="test",
    )


def _week(frame_factory: Frame) -> pd.DataFrame:
    """Thursday 2026-01-08 to Saturday 2026-01-10, the AHU on 06:00-16:00, a fouled coil on Friday."""
    days = [frame_factory(f"2026-01-{d:02d} 06:00", 10.0) for d in (8, 9, 10)]
    friday = days[1]
    late = friday.index >= friday.index[0] + pd.Timedelta(hours=2)
    friday.loc[late, "ccv_cmd"] = 1.0
    friday.loc[late, "sat"] = friday["sat_sp"] + 3.5
    return pd.concat(days)


def _evaluate(campus: relate.Connection, frame_factory: Frame) -> dict[str, Any]:
    scenarios = [
        _planted("C", "ahu_cooling_capacity_fault", "2026-01-09", "2026-01-10"),
        _planted("W", "ahu_after_hours_operation", "2026-01-01", "2026-01-31", days=[5, 6]),
    ]
    evaluation = evaluate_campus(campus, FrameSource(_week(frame_factory)), scenarios, tz=TZ)
    return summarise_campus(evaluation, store="fixture", scenario_file="inline")


def test_scores_count_entity_days(campus: relate.Connection, frame_factory: Frame) -> None:
    summary = _evaluate(campus, frame_factory)
    capacity, weekend = summary["faults"]
    assert capacity["observed"] == ["A1"]
    assert capacity["unobserved"] == ["V1"], "no capacity rule judges a VAV box"
    assert capacity["active_entity_days"] == 2
    assert capacity["rules"][0] | {"precision": None} == {
        "rule": "ahu_sat_high_cooling_saturated",
        "bound": True,
        "tp": 1,
        "fp": 0,
        "fn": 1,
        "precision": None,
        "recall": 0.5,
        "first_alarm": "2026-01-09",
        "days_to_first_alarm": 0,
    }
    assert capacity["combined"]["precision"] == capacity["rules"][0]["precision"] == 1.0
    assert capacity["missed_days"] == ["2026-01-10"]
    assert capacity["evidence_check"]["entity_days"] == 1
    assert capacity["evidence_check"]["alarmed"] == 1

    assert weekend["active_entity_days"] == 2, "Thursday is not a weekend day"
    by_rule = {r["rule"]: r for r in weekend["rules"]}
    assert by_rule["ahu_cooling_on_weekend"]["tp"] == 2
    assert by_rule["ahu_cooling_on_weekend"]["fp"] == 0
    assert by_rule["ahu_fan_on_unoccupied"]["bound"] is True
    assert weekend["evidence_check"] is None
    assert summary["rules"]["ahu_cooling_on_weekend"]["false_alarm_entity_days"] == 0


def test_alarms_outside_a_window_are_false(campus: relate.Connection, frame_factory: Frame) -> None:
    scenarios = [_planted("W", "ahu_after_hours_operation", "2026-01-10", "2026-01-31", days=[6])]
    evaluation = evaluate_campus(campus, FrameSource(_week(frame_factory)), scenarios, tz=TZ)
    summary = summarise_campus(evaluation, store="fixture", scenario_file="inline")
    weekend = summary["faults"][0]["rules"][0]
    assert (weekend["tp"], weekend["fp"]) == (1, 1), "Friday's alarm is outside this fault"
    assert summary["false_alarms"][0] | {"by_weekday": None} == {
        "rule": "ahu_cooling_on_weekend",
        "entity": "A1",
        "days": 1,
        "first": "2026-01-09",
        "last": "2026-01-09",
        "by_season": {"DJF": 1},
        "by_weekday": None,
    }
    assert any(g["rule"] == "ahu_sat_high_cooling_saturated" for g in summary["false_alarms"])


def _group(rule: str, entity: str, days: int, **counts: Any) -> dict[str, Any]:
    return {
        "rule": rule,
        "entity": entity,
        "days": days,
        "first": "2025-01-04",
        "last": "2025-01-04",
    } | counts


def test_report_reads_the_false_alarm_patterns(
    campus: relate.Connection, frame_factory: Frame, tmp_path: Path
) -> None:
    summary = _evaluate(campus, frame_factory)
    summary["false_alarms"] = [
        _group("zone_too_cold", "Z1", 9, by_season={"DJF": 9}, by_weekday={"Sun": 9}),
        _group("ahu_sat_high_cooling_saturated", "L1", 1, by_season={"JJA": 1}, by_weekday={"Sat": 1}),
    ]
    summary["unbound_rules"] = ["vav_damper_feedback_mismatch", "ahu_cooling_valve_not_tracking"]
    summary["unbound_reasons"] = {
        "ahu_cooling_valve_not_tracking": "not evaluable: no valve position point on 1 of 1 AHUs"
    }
    counts = {"tp": 3, "fp": 4, "fn": 0}
    summary["operating_schedules"] = [
        {
            "rule": "ahu_cooling_ramadan_offhours",
            "faults": ["R"],
            "units_with_schedule": ["L1"],
            "without_schedules": counts,
            "with_schedules": {**counts, "fp": 0},
            "false_alarms_removed": {"entity_days": 4, "entities": ["L1"], "by_weekday": {"Sat": 4}},
            "false_alarms_added": {"entity_days": 0, "entities": [], "by_weekday": {}},
            "newly_missed": [],
            "newly_found": [],
        }
    ]
    text = campus_markdown(summary)
    assert "**2 of 2 planted faults were detected.**" in text
    assert "| C | `ahu_sat_high_cooling_saturated` | 2 | 1 | 1 | 0 | 1.00 | 0.50 | 0 |" in text
    assert "| `zone_too_cold` | 9 | 1 | 100 % | Sun (100 %) |" in text
    assert "**Zone rules in winter.**" in text
    assert "**Library Saturdays in Ramadan.** Without schedules the Ramadan rule raised 4 false" in text
    assert "| `ahu_cooling_ramadan_offhours` | R | 1 | 3 / 4 / 0 | 3 / 0 / 0 | 4 | 0 | none |" in text
    assert "**Weekend pull-down.**" in text
    assert "`vav_damper_feedback_mismatch` needs damper_cmd, damper_pos, fan on the VAV" in text
    assert (
        "- `ahu_cooling_valve_not_tracking`: not evaluable: no valve position point on 1 of 1 AHUs." in text
    )
    assert "Active days with no alarm: 2026-01-10." in text

    summary["false_alarms"] = []
    assert "No false alarms." in campus_markdown(summary)
    paths = write_campus_reports(summary, tmp_path / "out")
    assert [p.suffix for p in paths] == [".json", ".md"]
    assert json.loads(paths[0].read_text())["dataset"]["store"] == "fixture"


@pytest.mark.skipif(not CAMPUS_STORE.exists(), reason="campus store not built")
def test_campus_command_scores_the_twin(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["campus", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    summary = json.loads((tmp_path / "campus_scenarios.json").read_text())
    assert summary["dataset"]["scenario_file"] == str(CAMPUS_SCENARIO.relative_to(CAMPUS_SCENARIO.parents[4]))
    faults = {f["id"]: f["combined"] for f in summary["faults"]}
    assert set(faults) == {"S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"}
    assert all(score["tp"] > 0 for score in faults.values()), "every planted fault is detected"
    assert faults["S3"]["precision"] == faults["S4"]["precision"] == faults["S6"]["precision"] == 1.0
    running = {f["id"] for f in summary["faults"] if f["open_at_end"]}
    assert running == {"S6", "S7", "S8", "S9"}, "the faults still running hold an open case on the last day"
    assert "## Still running when the data ends" in (tmp_path / "campus_scenarios.md").read_text()
    schedules = {row["rule"]: row for row in summary["operating_schedules"]}
    ramadan = schedules["ahu_cooling_ramadan_offhours"]
    assert ramadan["false_alarms_removed"]["entity_days"] > 0 and ramadan["newly_missed"] == []
    assert ramadan["with_schedules"]["fp"] < ramadan["without_schedules"]["fp"]
    assert "## Operating schedules from the graph" in (tmp_path / "campus_scenarios.md").read_text()


@pytest.mark.skipif(not CAMPUS_STORE.exists(), reason="campus store not built")
def test_rules_reproduce_the_committed_campus_faults() -> None:
    """Judging each date by the schedule edge in force changes nothing where edges carry no dates.

    The committed campus was built when the rules read one schedule per unit; every fault it
    holds must come back with the same id, status and span.
    """
    db = open_store(CAMPUS_STORE, read_only=True)
    stored = {
        row["id"]: (row["status"], row["first"], row["last"])
        for row in db.execute(
            "MATCH (f:Fault) RETURN f.id AS id, f.status AS status, "
            "toString(f.first_seen) AS first, toString(f.last_seen) AS last"
        ).fetchall()
    }
    config = FddConfig()
    source = ParquetSource(REPO_ROOT / "stores" / "timeseries" / CAMPUS_STORE.stem, tz=TZ)
    records = fault_records(run_rules(db, source, config), config)
    db.close()
    found = {
        f"{r.rule.id}:{r.equipment_id}:{r.case.first_seen:%Y%m%dT%H%M}": (
            r.status,
            iso_datetime(r.case.first_seen),
            iso_datetime(r.case.last_seen),
        )
        for r in records
    }
    assert len(records) == len(stored)
    assert set(found) == set(stored)
    assert found == stored
