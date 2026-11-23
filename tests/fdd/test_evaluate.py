"""Day-level scoring and the report, on hand-made detections; the real run is data-marked."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from barid.fdd.binding import Binding
from barid.fdd.cli import app
from barid.fdd.config import FddConfig
from barid.fdd.engine import Detection, RunResult
from barid.fdd.episodes import Episode
from barid.fdd.evaluate import (
    LbnlEvaluation,
    ScenarioDays,
    alarm_times,
    class_metrics,
    operating_days,
    predict,
    score_days,
    summarise,
)
from barid.fdd.lbnl import SCENARIOS, SDAHU_DIR, Scenario
from barid.fdd.report import confusion_svg, markdown, write_reports
from barid.fdd.rules import rules_for

TZ = "UTC"
SCENARIO = {s.key: s for s in SCENARIOS}


def _fan() -> pd.Series:
    index = pd.date_range("2018-01-02", "2018-01-04 23:59", freq="min", tz=TZ)
    hours = index.hour + index.minute / 60
    day = index.day
    on = ((day == 2) & (hours >= 8) & (hours < 18)) | ((day == 3) & (hours >= 8) & (hours < 8.5))
    on |= (day == 4) & (hours >= 7) & (hours < 19)
    return pd.Series(on.astype(float), index=index)


def _episode(start: str, end: str) -> Episode:
    first, last = pd.Timestamp(start, tz=TZ), pd.Timestamp(end, tz=TZ)
    return Episode(first, last, first + pd.Timedelta(minutes=59), 60.0, 1.0, 2.0)


def _detection(rule_id: str, *episodes: Episode) -> Detection:
    (rule,) = rules_for([rule_id])
    return Detection(Binding(rule, "A1", {}), episodes, 600.0, pd.Timedelta(minutes=1))


def _result(*detections: Detection) -> RunResult:
    return RunResult(detections, (), ("ets_low_delta_t",), None, None)


def test_operating_days_need_an_hour_of_fan() -> None:
    days = operating_days(_fan())
    assert [d.day for d in days.index] == [2, 4]
    assert days["operating_min"].tolist() == [600.0, 720.0]
    assert days["first_on"].iloc[1] == pd.Timestamp("2018-01-04 07:00", tz=TZ)


def test_alarm_times_split_episodes_across_midnight() -> None:
    days = pd.DatetimeIndex(["2018-01-02", "2018-01-03", "2018-01-04"], tz=TZ)
    alarms = alarm_times(
        [_detection("zone_too_cold", _episode("2018-01-02 22:00", "2018-01-03 01:00"))], days
    )
    assert alarms["zone_too_cold"].tolist() == [
        pd.Timestamp("2018-01-02 22:59", tz=TZ),
        pd.Timestamp("2018-01-03 00:00", tz=TZ),
        pd.NaT,
    ]
    assert alarm_times([], days).empty


def test_more_specific_diagnosis_wins() -> None:
    stamp = pd.Timestamp("2018-01-02 10:00", tz=TZ)
    alarms = pd.DataFrame(
        {
            "ahu_cooling_valve_not_closing": [stamp, stamp, pd.NaT],
            "ahu_cooling_valve_not_tracking": [stamp, pd.NaT, pd.NaT],
        },
        index=pd.DatetimeIndex(["2018-01-02", "2018-01-03", "2018-01-04"], tz=TZ),
    )
    assert predict(alarms).tolist() == ["cooling_valve_stuck", "cooling_valve_leak", "none"]


def _runs() -> list[ScenarioDays]:
    operating = operating_days(_fan())
    stuck = _result(
        _detection("ahu_cooling_valve_not_tracking", _episode("2018-01-02 10:00", "2018-01-02 12:00")),
        _detection(
            "ahu_cooling_valve_not_closing",
            _episode("2018-01-02 09:00", "2018-01-02 10:30"),
            _episode("2018-01-04 08:00", "2018-01-04 09:30"),
        ),
        _detection("zone_too_cold", _episode("2018-01-04 08:00", "2018-01-04 09:30")),
    )
    return [
        score_days(SCENARIO["fault_free"], "all_points", operating, _result()),
        score_days(SCENARIO["valve_stuck"], "all_points", operating, stuck),
    ]


def test_scoring_metrics_latency_and_report(tmp_path: Path) -> None:
    runs = _runs()
    stuck = runs[1].days
    assert stuck["predicted"].tolist() == ["cooling_valve_stuck", "cooling_valve_leak"]
    assert stuck["correct_at"].iloc[0] == pd.Timestamp("2018-01-02 10:59", tz=TZ)
    assert pd.isna(stuck["correct_at"].iloc[1])
    metrics = class_metrics(runs)
    assert metrics["cooling_valve_stuck"] == {
        "support_days": 2,
        "tp": 1,
        "fp": 0,
        "fn": 1,
        "precision": 1.0,
        "recall": 0.5,
        "f1": pytest.approx(0.6667),
    }
    assert set(metrics) == {"cooling_valve_stuck"}, "only classes some file is labelled with are scored"

    summary = summarise(LbnlEvaluation(FddConfig(), {"all_points": runs, "basic_points": runs}, {"x": [1]}))
    full = summary["variants"]["all_points"]
    scenario = full["scenarios"]["valve_stuck"]
    assert full["false_alarm_rate"] == 0.0
    assert scenario["latency"]["operating_hours_to_first"] == pytest.approx(3.0)
    assert scenario["latency"]["within_day_min"]["median"] == pytest.approx(179.0)
    assert scenario["confusion"]["cooling_valve_leak"] == 1
    assert scenario["correct_rate_by_season"] == {"DJF": 0.5}
    assert scenario["rule_alarm_days"]["zone_too_cold"] == 1
    assert summary["protocol"]["unscored_rules"] == ["zone_too_cold"]

    text = markdown(summary)
    assert "**False alarms: 0 of 2 fault-free operating days (0.0 %).**" in text
    assert "| Valve stuck 50 % | 2 | 0 | **1** | 1 |" in text
    assert "`ets_low_delta_t` needs chws_temp, chwr_temp on the ETS" in text
    svg = ET.fromstring(confusion_svg(summary))  # noqa: S314 - our own output, not untrusted input
    assert svg.tag.endswith("svg")
    titles = [t.text or "" for t in svg.iter("{http://www.w3.org/2000/svg}title")]
    assert "Valve stuck 50 % diagnosed as Valve leak: 1 of 2 days (50 %)" in titles

    paths = write_reports(summary, tmp_path / "out")
    assert [p.suffix for p in paths] == [".json", ".md", ".svg"]
    assert json.loads(paths[0].read_text())["variants"]["all_points"]["false_alarm_rate"] == 0.0


def test_unknown_scenario_labels_fall_back_to_titles() -> None:
    odd = Scenario("odd", "odd.csv", "Something odd", None)
    run = score_days(odd, "all_points", operating_days(_fan()), _result())
    summary = summarise(LbnlEvaluation(FddConfig(), {"all_points": [run]}))
    assert "Something odd" in confusion_svg(summary)
    assert np.all(run.days["predicted"].to_numpy() == "none")


@pytest.mark.data
@pytest.mark.skipif(not (SDAHU_DIR / "AHU_annual.csv").exists(), reason="LBNL SDAHU not downloaded")
def test_real_evaluation_holds_its_headline(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["evaluate", "--out", str(tmp_path), "--no-package"])
    assert result.exit_code == 0, result.output
    summary = json.loads((tmp_path / "lbnl_eval.json").read_text())
    full = summary["variants"]["all_points"]
    assert full["false_alarm_rate"] == 0.0
    assert set(full["classes"]) == {
        "cooling_valve_stuck",
        "cooling_valve_leak",
        "oa_damper",
        "temperature_sensor",
    }
    assert summary["data_checks"]["valve_leak_position_when_commanded_closed"] == pytest.approx(0.1)
    assert "oa_bias" in summary["protocol"]["excluded"]
