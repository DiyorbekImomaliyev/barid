"""The scenario file: loads, resolves its references and rejects broken ones."""

from __future__ import annotations

import datetime as dt
from importlib import resources
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from barid.twin.scenario import CampusScenario, minutes

SCENARIO_IDS = {"S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9"}


def _raw() -> dict[str, Any]:
    text = resources.files("barid.twin").joinpath("scenarios/doha_campus.yaml").read_text()
    loaded: dict[str, Any] = yaml.safe_load(text)
    return loaded


def test_campus_is_fictional_and_complete(campus: CampusScenario) -> None:
    assert campus.id == "qa-doh-campus"
    assert [b.code for b in campus.buildings] == ["LH", "LIB", "ENG", "ADM"]
    assert {s.id for s in campus.scenarios} == SCENARIO_IDS
    assert [i.id for i in campus.interventions] == ["I1", "I2"]
    assert (campus.start, campus.end) == (dt.date(2024, 1, 1), dt.date(2026, 10, 31))
    assert campus.design_end == dt.date(2025, 12, 31)


def test_every_scenario_entity_exists_and_window_is_inside_the_period(campus: CampusScenario) -> None:
    ids = campus.entity_ids
    for s in campus.scenarios:
        assert campus.start <= s.start <= s.end <= campus.end, s.id
        for group in s.entities.values():
            assert set(group) <= ids, s.id


def test_intervention_follows_the_fault_it_fixes(campus: CampusScenario) -> None:
    fix = campus.interventions[0]
    assert fix.fixes is not None
    fault = campus.scenario(fix.fixes)
    assert fix.date == fault.end + dt.timedelta(days=1)
    assert set(fix.entities["zones"]) == set(fault.entities["zones"])


def test_i2_is_a_break_day_setback_not_an_hours_change(campus: CampusScenario) -> None:
    fix = campus.interventions[1]
    assert (fix.kind, fix.fixes, fix.date) == ("schedule_change", None, dt.date(2026, 1, 4))
    assert fix.text("change") == "setpoint"
    new, old = campus.schedules[fix.text("schedule")], campus.schedules[fix.text("replaces")]
    for day_type in ("term", "break", "ramadan", "saturday", "closed"):
        assert new.windows(day_type) == old.windows(day_type), day_type
    assert (new.setback, old.setback) == (("break",), ())
    assert fix.reporting == (dt.date(2026, 1, 4), dt.date(2026, 10, 31))


def test_schedule_change_must_say_what_it_changes() -> None:
    raw = _raw()
    raw["interventions"][1]["params"]["change"] = "hours"
    with pytest.raises(ValidationError, match="change must be 'setpoint'"):
        CampusScenario.model_validate(raw)


def test_a_setback_needs_hours_to_apply_in() -> None:
    raw = _raw()
    raw["schedules"]["teaching_break_setback"]["setback"] = ["saturday"]
    with pytest.raises(ValidationError, match="none on saturday"):
        CampusScenario.model_validate(raw)


def test_schedule_change_missing_a_served_zone_is_rejected() -> None:
    raw = _raw()
    raw["interventions"][1]["entities"]["zones"] = raw["interventions"][1]["entities"]["zones"][1:]
    with pytest.raises(ValidationError, match="I2"):
        CampusScenario.model_validate(raw)


def test_design_period_must_start_with_the_scenario_period() -> None:
    raw = _raw()
    raw["design_period"]["start"] = dt.date(2024, 2, 1)
    with pytest.raises(ValidationError, match="design"):
        CampusScenario.model_validate(raw)


def test_until_keeps_what_had_happened_by_the_horizon(campus: CampusScenario) -> None:
    snapshot = campus.until(dt.date(2025, 12, 31))
    assert (snapshot.start, snapshot.end, snapshot.design_end) == (
        dt.date(2024, 1, 1),
        dt.date(2025, 12, 31),
        dt.date(2025, 12, 31),
    )
    assert [i.id for i in snapshot.interventions] == ["I1"]
    assert max(t.end for t in snapshot.academic_terms) <= dt.date(2026, 1, 10)
    assert all(t.start <= snapshot.end for t in snapshot.academic_terms)
    assert campus.until(dt.date(2024, 6, 30)).design_end == dt.date(2024, 6, 30)


def test_unknown_entity_is_rejected() -> None:
    raw = _raw()
    raw["scenarios"][0]["entities"]["zones"] = ["LH-NOWHERE"]
    with pytest.raises(ValidationError, match="LH-NOWHERE"):
        CampusScenario.model_validate(raw)


def test_typed_parameters(campus: CampusScenario) -> None:
    assert campus.scenario("S2").number("capacity_factor") == pytest.approx(0.4)
    assert campus.scenario("S3").integers("days") == (5, 6)
    assert campus.scenario("S3").windows("hours") == ((7 * 60, 20 * 60),)
    assert campus.scenario("S5").windows("schedule") == ((390, 930),)
    with pytest.raises(TypeError):
        campus.scenario("S2").integers("capacity_factor")


@pytest.mark.parametrize(("clock", "expected"), [("00:00", 0), ("09:30", 570), ("24:00", 1440)])
def test_minutes(clock: str, expected: int) -> None:
    assert minutes(clock) == expected


def test_minutes_rejects_nonsense() -> None:
    with pytest.raises(ValueError, match="invalid clock"):
        minutes("25:61")
