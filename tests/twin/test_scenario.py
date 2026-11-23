"""The scenario file: loads, resolves its references and rejects broken ones."""

from __future__ import annotations

import datetime as dt
from importlib import resources
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from barid.twin.scenario import CampusScenario, minutes

SCENARIO_IDS = {"S1", "S2", "S3", "S4", "S5"}


def _raw() -> dict[str, Any]:
    text = resources.files("barid.twin").joinpath("scenarios/doha_campus.yaml").read_text()
    loaded: dict[str, Any] = yaml.safe_load(text)
    return loaded


def test_campus_is_fictional_and_complete(campus: CampusScenario) -> None:
    assert campus.id == "qa-doh-campus"
    assert [b.code for b in campus.buildings] == ["LH", "LIB", "ENG", "ADM"]
    assert {s.id for s in campus.scenarios} == SCENARIO_IDS
    assert [i.id for i in campus.interventions] == ["I1"]
    assert (campus.start, campus.end) == (dt.date(2024, 1, 1), dt.date(2025, 12, 31))


def test_every_scenario_entity_exists_and_window_is_inside_the_period(campus: CampusScenario) -> None:
    ids = campus.entity_ids
    for s in campus.scenarios:
        assert campus.start <= s.start <= s.end <= campus.end, s.id
        for group in s.entities.values():
            assert set(group) <= ids, s.id


def test_intervention_follows_the_fault_it_fixes(campus: CampusScenario) -> None:
    fix = campus.interventions[0]
    fault = campus.scenario(fix.fixes)
    assert fix.date == fault.end + dt.timedelta(days=1)
    assert set(fix.entities["zones"]) == set(fault.entities["zones"])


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
