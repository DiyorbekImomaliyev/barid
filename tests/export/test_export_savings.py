"""The Savings screen's daily series, from the committed measurement reports and the campus store."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import relate

from barid.export import ExportOptions, export_connection
from barid.export.savings import FORMAT, REPORT_DIR, savings_series
from barid.store import open_store

_ROOT = Path(__file__).resolve().parents[2]
_CAMPUS = _ROOT / "stores" / "qa-doh-campus.rl"
_HOTEL = _ROOT / "stores" / "qa-doh-hotel.rl"


@pytest.fixture(scope="module")
def campus() -> Iterator[relate.Connection]:
    db = open_store(_CAMPUS, read_only=True)
    yield db
    db.close()


def test_each_measured_fix_carries_its_report_in_electricity(campus: relate.Connection) -> None:
    savings = savings_series(campus)
    assert savings is not None and savings["format"] == FORMAT
    assert set(savings["fixes"]) == {"I1", "I2"}
    for intervention, fix in savings["fixes"].items():
        report = json.loads((REPORT_DIR / f"campus_{intervention}.json").read_text("utf-8"))
        with (REPORT_DIR / f"campus_{intervention}_daily.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        ratio = report["outcome"]["saved_kwh_elec"] / report["outcome"]["saved_kwh"]
        assert fix["meter"] == report["meter"]
        assert fix["reporting"] == report["plan"]["reporting"]
        assert fix["window"] == report["plan"]["window_key"]
        assert len(fix["days"]) == len(rows) == report["plan"]["window_days"]
        day, baseline, actual = fix["days"][3]
        assert day == rows[3]["day"]
        assert baseline == pytest.approx(float(rows[3]["baseline_kwh"]) * ratio, abs=0.05)
        assert actual == pytest.approx(float(rows[3]["actual_kwh"]) * ratio, abs=0.05)


def test_the_calendar_runs_stay_inside_the_reporting_period_and_leave_term_out(
    campus: relate.Connection,
) -> None:
    savings = savings_series(campus)
    assert savings is not None
    for fix in savings["fixes"].values():
        start, end = fix["reporting"]
        runs = fix["calendar"]
        assert runs, "a year of reporting holds breaks"
        assert all(start <= first <= last <= end for first, last, _ in runs)
        assert {kind for _, _, kind in runs} <= {"break", "ramadan", "saturday", "closed"}
    assert any(kind == "ramadan" for _, _, kind in savings["fixes"]["I1"]["calendar"])


def test_a_report_for_another_meter_is_left_out(campus: relate.Connection, tmp_path: Path) -> None:
    for intervention in ("I1", "I2"):
        for suffix in (".json", "_daily.csv"):
            name = f"campus_{intervention}{suffix}"
            (tmp_path / name).write_bytes((REPORT_DIR / name).read_bytes())
    report = json.loads((tmp_path / "campus_I1.json").read_text("utf-8"))
    report["meter"] = "OTHER-M-CHW"
    (tmp_path / "campus_I1.json").write_text(json.dumps(report), "utf-8")
    savings = savings_series(campus, tmp_path)
    assert savings is not None and set(savings["fixes"]) == {"I2"}


def test_the_bundle_carries_savings_json_for_the_campus_and_not_the_hotel(tmp_path: Path) -> None:
    options = ExportOptions(update_index=False)
    db = open_store(_CAMPUS, read_only=True)
    try:
        manifest = export_connection(db, tmp_path / "c", dataset_id="c", source_name="c.rl", options=options)
    finally:
        db.close()
    assert manifest["files"]["savings"] == "savings.json"
    assert json.loads((tmp_path / "c" / "savings.json").read_text("utf-8"))["format"] == FORMAT

    hotel = open_store(_HOTEL, read_only=True)
    try:
        plain = export_connection(hotel, tmp_path / "h", dataset_id="h", source_name="h.rl", options=options)
    finally:
        hotel.close()
    assert "savings" not in plain["files"]
    assert not (tmp_path / "h" / "savings.json").exists()
