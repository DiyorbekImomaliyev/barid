"""How a cited estimate reads on each finding, and how the renderer shows it."""

from __future__ import annotations

from pathlib import Path

import pytest
from rich.console import Console

from barid.agent.diagnosis import Diagnosis, Finding
from barid.agent.render import render_diagnosis
from barid.agent.savings import SavingEstimate
from barid.agent.scope import saving_views
from barid.agent.session import load_session
from barid.agent.settings import SESSIONS


def _standby(estimate_id: str, areas: dict[str, float]) -> SavingEstimate:
    zones = [{"zone": z, "fault": f"f:{z}", "unscheduled_area_m2": a} for z, a in areas.items()]
    credited = sum(1 for a in areas.values() if a > 0)
    return SavingEstimate(
        estimate_id=estimate_id,
        measure="zone_standby",
        fault_ids=sorted(f"f:{z}" for z in areas),
        building="B",
        kwh=1000.0 * credited,
        kwh_low=700.0 * credited,
        kwh_high=1300.0 * credited,
        period="per year",
        method="m",
        inputs={"zones": zones},
        assumptions=[],
        simulated=True,
    )


def _finding(zones: list[str], saving: SavingEstimate | None) -> Finding:
    return Finding(
        claim=f"about {', '.join(zones)}",
        fault_ids=[f"f:{z}" for z in zones],
        entity_ids=zones,
        evidence=[],
        recommended_action="a",
        confidence=0.5,
        severity=None,
        severity_level=None,
        saving=saving,
        outcomes=[],
        path=[],
        unknown_ids=[],
        issues=[],
    )


def test_one_estimate_reads_once_with_its_scope() -> None:
    wide = _standby("EST-wide", {"Z1": 0.0, "Z2": 0.0, "Z3": 300.0, "Z4": 300.0})
    nothing = _standby("EST-none", {"Z5": 0.0})
    blocked = SavingEstimate(
        estimate_id="EST-x",
        measure=None,
        fault_ids=["f:E1"],
        building=None,
        kwh=None,
        kwh_low=None,
        kwh_high=None,
        period="n/a",
        method="none",
        inputs={},
        assumptions=[],
        simulated=None,
        reason="No estimator.",
    )
    findings = [
        _finding(["Z3", "Z4"], wide),
        _finding(["Z1", "Z2"], wide),  # asked about, but credited nothing
        _finding(["Z3"], wide),
        _finding(["Z1"], wide),
        _finding(["Z9"], wide),  # never asked about
        _finding(["Z5"], nothing),
        _finding(["E1"], blocked),
        _finding(["Z8"], None),
    ]
    views = saving_views(findings)
    assert [None if v is None else v.status for v in views] == [
        "quantified",
        "not quantified",
        "repeat",
        "repeat",
        "outside",
        "not quantified",
        "not estimable",
        None,
    ]
    first, uncredited, repeat, again, outside, zero, unestimable, _ = views
    assert first is not None and first.kwh == 2000.0 and first.covers == ("Z3", "Z4")
    assert "covers Z3, Z4 only" in first.describe()
    assert uncredited is not None and uncredited.kwh is None
    assert "not quantified for this finding; its number credits Z3, Z4 only" in uncredited.describe()
    assert repeat is not None and repeat.kwh is None and "finding 1, not an additional" in repeat.describe()
    assert again is not None and again.carrier == 1 and "finding 2" in again.describe()
    assert outside is not None and outside.kwh is None and "covers other faults" in outside.describe()
    assert zero is not None and zero.kwh is None and "not quantified" in zero.describe()
    assert "0 kWh" not in zero.describe() and "2,000" not in uncredited.describe()
    assert unestimable is not None and unestimable.describe() == "EST-x: not estimable. No estimator."
    assert [v.carried for v in views if v is not None] == [True, True, False, False, False, True, True]


def test_a_not_quantified_estimate_never_renders_as_zero() -> None:
    diagnosis = Diagnosis(
        question="q",
        model="m",
        building="B",
        summary="s",
        findings=[_finding(["Z5"], _standby("EST-none", {"Z5": 0.0}))],
        open_questions=[],
        issues=[],
    )
    console = Console(record=True, width=200)
    render_diagnosis(console, diagnosis)
    text = console.export_text()
    assert "EST-none zone_standby: not quantified" in text and "~0 kWh" not in text


@pytest.mark.parametrize("session", sorted(SESSIONS.glob("*.json")), ids=lambda p: p.stem)
def test_no_recorded_answer_reads_one_estimate_as_two_savings(session: Path) -> None:
    views = [v for v in saving_views(load_session(session).diagnosis.findings) if v is not None]
    quantified = [v.estimate.estimate_id for v in views if v.kwh is not None]
    assert len(quantified) == len(set(quantified))
    assert all(
        v.estimate.kwh != 0 or v.status != "quantified" for v in views if v.estimate.measure == "zone_standby"
    )
