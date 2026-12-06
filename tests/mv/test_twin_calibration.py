"""The calibrated interval on the twins' placebo units: scoring, coverage by weather pair, the report."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from barid.export.proofs import placebo_proof, proofs_json
from barid.export.wire import ExportError
from barid.mv import calibrate as cal
from barid.mv.calibrate import EVERY_HOUR, TwinScore
from barid.mv.campus import EVERY_DAY, PlaceboWindow, score_twin_placebos
from barid.mv.plan import Hours, Window

REPO = Path(__file__).resolve().parents[2]
PAIRS = [(y, y + 1) for y in range(2016, 2025)]
BREAK = PlaceboWindow(Window((Hours("break", 420, 900),)), (dt.date(2026, 1, 4), dt.date(2026, 10, 31)))


def _score(meter: str, role: str, pair: tuple[int, int], error: float, *, twin: str = "campus") -> TwinScore:
    predicted = 1000.0
    return TwinScore(
        unit=f"{meter}:{pair[0]}-{pair[1]}",
        twin=twin,
        meter=meter,
        role=role,
        fit_year=pair[0],
        predict_year=pair[1],
        window=EVERY_HOUR,
        selected="Calendar-aware TOWT",
        cv_rmse=20.0,
        nmbe=0.5,
        predicted_kwh=predicted,
        metered_kwh=predicted * (1.0 - error),
    )


def _units(n_meters: int, role: str, *, seed: int, twin: str = "campus") -> list[TwinScore]:
    """Exchangeable errors: every unit's zero saving is a draw from one distribution."""
    rng = np.random.default_rng(seed)
    return [
        _score(f"{twin}-{role}-{m}", role, pair, float(rng.normal(0.0, 0.03)), twin=twin)
        for m in range(n_meters)
        for pair in PAIRS
    ]


def test_a_units_error_is_the_saving_it_shows_where_the_truth_is_zero() -> None:
    s = _score("M", "building", (2016, 2017), 0.05)
    assert s.error == pytest.approx(0.05)
    assert s.pair == "2016-2017" and s.meets_g14_baseline


def test_the_scored_units_survive_their_csv(tmp_path: Path) -> None:
    scores = _units(2, "air_unit", seed=3)
    path = tmp_path / "units.csv"
    path.write_text(cal.twin_scores_csv(scores), encoding="utf-8")
    again = cal.read_twin_scores(path)
    assert len(again) == len(scores)
    errors = [s.error for s in sorted(again, key=lambda s: s.unit)]
    assert errors == pytest.approx([s.error for s in sorted(scores, key=lambda s: s.unit)], abs=1e-3)
    with pytest.raises(FileNotFoundError, match="barid twin placebo"):
        cal.read_twin_scores(tmp_path / "missing.csv")


def test_coverage_leaves_one_weather_pair_out_by_twin_and_role() -> None:
    scores = (
        _units(7, "air_unit", seed=1)
        + _units(4, "building", seed=2)
        + _units(1, "building", seed=4, twin="hotel")
    )
    summary = cal.twin_summary(scores, {EVERY_HOUR: ["I1"]}, {"outputs": {"digest": "abc"}})
    window = summary["windows"][0]
    assert window["key"] == EVERY_HOUR and window["plans"] == ["I1"]
    unit = window["by_group"]["campus air_unit"]
    assert (
        unit["validated"] and unit["units"] == 63 and set(unit["by_pair"]) == {f"{a}-{b}" for a, b in PAIRS}
    )
    assert 0.80 <= unit["covered"] / unit["units"] <= 1.0  # exchangeable draws: near 90 %
    assert window["by_group"]["hotel building"] == {
        "units": 9,
        "validated": False,
        "note": "too few units to calibrate alone",
    }
    assert window["by_role"]["building"]["units"] == 36  # the hotel's 9 could not be validated alone
    assert window["pooled"]["units"] == 63 + 36
    assert summary["data"]["simulated"] is True and summary["data"]["placebo_digest"] == "abc"
    assert cal.twin_evidence(summary, "campus", "air_unit", EVERY_HOUR) == unit["coverage_pct"]
    assert cal.twin_evidence(summary, "hotel", "building", EVERY_HOUR) is None
    text = cal.twin_markdown(summary)
    assert "Simulated data" in text and "too few units" in text


def test_a_hotel_without_a_dated_fix_says_what_it_would_need() -> None:
    scenario = yaml.safe_load((REPO / "src/barid/twin/scenarios/doha_hotel.yaml").read_text())
    scores = _units(1, "building", seed=4, twin="hotel") + _units(2, "riser", seed=5, twin="hotel")
    answer = cal.hotel_answer({**scenario, "interventions": []}, scores)
    assert answer["dated_fix"] is None
    assert "no dated fix" in answer["finding"] and "H1 (" in answer["finding"]
    assert any("room-nights" in need for need in answer["needs"])
    assert any("9 building, 18 riser units" in need for need in answer["needs"])
    text = cal.twin_markdown(cal.twin_summary(scores, {}, {}, hotel=answer))
    assert "## The hotel" in text and "No fix is invented here." in text


def test_the_hotel_names_its_dated_fix_and_what_a_guest_room_fix_still_needs() -> None:
    scenario = yaml.safe_load((REPO / "src/barid/twin/scenarios/doha_hotel.yaml").read_text())
    scores = _units(1, "building", seed=4, twin="hotel") + _units(2, "riser", seed=5, twin="hotel")
    answer = cal.hotel_answer(scenario, scores)
    assert answer["dated_fix"] == ["I3"] and "I3" in answer["finding"]
    assert [n.split(" ", 1)[0] for n in answer["needs"]] == ["room-nights", "at"]
    text = cal.twin_markdown(cal.twin_summary(scores, {}, {}, hotel=answer))
    assert "No fix is invented here." not in text and "would need:" not in text


def test_the_committed_report_meets_its_target_and_reaches_the_proofs() -> None:
    """Every validated row of the committed twin report is within 90 % ± 5 %, and the proof copies it."""
    summary = cal.read_twin_summary()
    assert summary is not None, "run `barid mv placebo`"
    target = summary["target"]
    rows = [w["pooled"] for w in summary["windows"]]
    rows += [r for w in summary["windows"] for r in w["by_role"].values()]
    for row in rows:
        assert abs(row["coverage_pct"] - target["coverage_pct"]) <= target["tolerance_pct"], row
    assert {p for w in summary["windows"] for p in w["plans"]} == {"I1", "I2", "I3"}


def test_proofs_carry_the_placebo_coverage_unchanged() -> None:
    """``proofs.json`` holds every window's building, air-unit and pooled coverage, read, never typed."""
    report = json.loads((cal.REPORT_DIR / cal.PLACEBO_JSON).read_text(encoding="utf-8"))
    proof = json.loads(proofs_json())["placebo_interval"]
    assert proof == placebo_proof(report)
    assert proof["source"] == cal.PLACEBO_REPORT and proof["simulated"] is True
    assert proof["target"] == {"coverage_pct": 90, "tolerance_pct": 5}
    windows = {w["window"]: w for w in proof["windows"]}
    assert len(windows) == 3 and EVERY_HOUR in windows
    assert sorted(p for w in proof["windows"] for p in w["plans"]) == ["I1", "I2", "I3"]
    for w in report["windows"]:
        cells = windows[w["key"]]["coverage"]
        assert cells == {
            "building": w["by_role"]["building"],
            "air_unit": w["by_role"]["air_unit"],
            "pooled": w["pooled"],
        }
        for cell in cells.values():
            assert cell["coverage_pct"] == pytest.approx(100 * cell["covered"] / cell["units"], abs=0.01)
    with pytest.raises(ExportError, match="barid mv placebo"):
        proofs_json(placebo=REPO / "missing.json")


def test_a_held_out_pairs_units_never_calibrate_its_interval() -> None:
    """A pair whose units all sit far outside the others is uncovered: it was not in its own calibration."""
    scores = _units(7, "air_unit", seed=1)
    shifted = [
        _score(s.meter, s.role, (s.fit_year, s.predict_year), 0.5) if s.pair == "2020-2021" else s
        for s in scores
    ]
    window = cal.twin_summary(shifted, {}, {})["windows"][0]
    assert window["by_group"]["campus air_unit"]["by_pair"]["2020-2021"]["covered"] == 0


def test_a_subject_uses_every_unit_of_its_twin_role_and_window() -> None:
    scores = _units(7, "air_unit", seed=1) + _units(4, "building", seed=2)
    bounds = cal.twin_bounds(scores, "campus", "air_unit", EVERY_HOUR)
    expected = cal.conformal_bounds([s.error for s in scores if s.role == "air_unit"])
    assert bounds == expected and bounds is not None and bounds.units == 63
    assert cal.twin_bounds(scores, "campus", "air_unit", "break 07:00-15:00, every day") is None
    assert cal.twin_bounds(scores[:10], "campus", "air_unit", EVERY_HOUR) is None  # below 19 units


@pytest.fixture
def placebo_folder(tmp_path: Path, make_building: Callable[..., pd.DataFrame]) -> Path:
    """Three weather years of one campus meter on the 2025 calendar, in the twin's long form."""
    index = pd.date_range("2025-01-01", "2025-12-31 23:00", freq="h", tz="Asia/Qatar")
    rows = []
    for year, seed in ((2016, 1), (2017, 2), (2018, 3)):
        frame = make_building("2025-01-01", len(index), seed=seed)
        frame.index = index
        warm = frame["temperature_c"] + 0.5 * (year - 2016)
        weather = pd.DataFrame(
            {"WS.OAT": warm, "WS.OA_RH": 50.0 + 0.0 * warm, "WS.OA_WBT": warm - 5.0}, index=index
        )
        meter = pd.DataFrame(
            {"M-CHW": frame["load_kwh"] + 2.0 * (warm - frame["temperature_c"])}, index=index
        )
        for name, wide in (("weather", weather), ("campus", meter)):
            (tmp_path / name).mkdir(exist_ok=True)
            long = wide.rename_axis("timestamp").reset_index().melt("timestamp", var_name="stream_id")
            long.to_parquet(tmp_path / name / f"{year}.parquet")
        rows += [
            {
                "twin": "campus",
                "meter": "M-CHW",
                "role": "building",
                "fit_year": year,
                "predict_year": year + 1,
            }
        ]
    pd.DataFrame(rows[:2]).to_csv(tmp_path / "units.csv", index=False)
    return tmp_path


def test_each_placebo_unit_is_scored_like_a_subject(placebo_folder: Path) -> None:
    scenario = yaml.safe_load((REPO / "src/barid/twin/scenarios/doha_campus.yaml").read_text())
    scores = score_twin_placebos(placebo_folder, scenario, [EVERY_DAY, BREAK])
    assert {(s.unit, s.window) for s in scores} == {
        (f"M-CHW:{a}-{b}", w) for a, b in ((2016, 2017), (2017, 2018)) for w in (EVERY_HOUR, BREAK.key)
    }
    whole = {s.unit: s for s in scores if s.window == EVERY_HOUR}
    part = {s.unit: s for s in scores if s.window == BREAK.key}
    for unit, s in whole.items():
        assert s.selected in {"Time-of-week TOWT", "Calendar-aware TOWT", "Calendar-aware TOWT + humidity"}
        assert 0 < part[unit].predicted_kwh < s.predicted_kwh  # the break window is part of the year
        assert abs(s.error) < 0.1
