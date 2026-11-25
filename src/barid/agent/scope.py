"""How each finding's cited saving estimate reads (ADR-005).

The model cites an estimate by id; what that number may be said to cover is decided here,
by code, from the recorded Diagnosis alone. Several findings may cite one estimate, and a
zone-standby estimate credits only the zones with teaching area that no class uses, which
may be fewer than it was asked about. So a cited estimate reads one of five ways:

``quantified``
    The estimate puts a number on this finding: the first finding (most important first)
    whose faults or zones it credits. When it credits fewer zones than it was asked about it
    names them ("covers LH-L1-Z3, LH-L1-Z4 only").
``not quantified``
    The estimate was asked about this finding's faults but credits none of them: zone standby
    counts only teaching area with no class in the timetable, and these zones have none. Its
    zero is not a measured zero, and a number it gives for other zones is not this finding's.
``not estimable``
    Barid has no estimator for these faults; the estimate says why.
``repeat``
    An earlier finding already carries this estimate in the same way, so it is not stated as
    a second saving.
``outside``
    The estimate was not asked about any of this finding's faults or zones.

A finding *carries* its estimate when it reads as quantified, not quantified or not
estimable: the model asked Barid to size a fix for the faults this finding cites. The
ledger proposes an Intervention only for such a finding
(:func:`barid.agent.ledger.write_judgments`). Everything here is derived from fields the
Diagnosis already records, so sessions recorded before this module replay unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from barid.agent.diagnosis import Finding
from barid.agent.savings import SavingEstimate

__all__ = ["CARRIED", "SavingView", "saving_views"]

Status = Literal["quantified", "repeat", "outside", "not quantified", "not estimable"]
CARRIED: frozenset[Status] = frozenset({"quantified", "not quantified", "not estimable"})


@dataclass(frozen=True, slots=True)
class SavingView:
    """One finding's cited estimate, as it may be stated."""

    estimate: SavingEstimate
    status: Status
    covers: tuple[str, ...]
    """Zones a zone-standby estimate credits, stated when it credits fewer than it was asked
    about or none of this finding's."""
    carrier: int
    """Index of the finding that carries the estimate (this one, unless ``repeat``)."""

    @property
    def carried(self) -> bool:
        return self.status in CARRIED

    @property
    def kwh(self) -> float | None:
        """The saving this finding may quote, or None."""
        return self.estimate.kwh if self.status == "quantified" else None

    def describe(self) -> str:
        """The estimate as it reads on this finding, in one line."""
        e = self.estimate
        only = f"{', '.join(self.covers)} only"
        if self.status == "quantified":
            spread = (
                "" if e.kwh_low is None or e.kwh_high is None else f" ({e.kwh_low:,.0f}-{e.kwh_high:,.0f})"
            )
            scope = f", covers {only}" if self.covers else ""
            return f"{e.estimate_id} {e.measure}: {e.kwh or 0:,.0f} {e.unit}{spread}, {e.period}{scope}"
        if self.status == "not quantified":
            if self.covers:
                return (
                    f"{e.estimate_id} {e.measure}: not quantified for this finding; its number credits "
                    f"{only}, not this finding's zones"
                )
            return (
                f"{e.estimate_id} {e.measure}: not quantified; the method credits only teaching area "
                "with no class in the timetable, and these zones have none"
            )
        if self.status == "repeat":
            return f"{e.estimate_id}: the estimate of finding {self.carrier + 1}, not an additional saving"
        if self.status == "outside":
            return f"{e.estimate_id} covers other faults than this finding's; no saving is quantified for it"
        return f"{e.estimate_id}: not estimable. {e.reason}"


def saving_views(findings: Sequence[Finding]) -> list[SavingView | None]:
    """How each finding's estimate reads, in finding order (None where none is cited)."""
    carriers: dict[tuple[str, bool], int] = {}
    views: list[SavingView | None] = []
    for index, finding in enumerate(findings):
        estimate = finding.saving
        if estimate is None:
            views.append(None)
            continue
        zones = _zones(estimate)
        credited = tuple(z for z, area in zones.items() if area > 0)
        asked = bool(set(estimate.fault_ids) & set(finding.fault_ids))
        hit = _credits(estimate, finding, credited) if zones else asked
        key = (estimate.estimate_id, hit)
        status: Status
        if not (hit or asked):
            status = "outside"
        elif key in carriers:
            status = "repeat"
        else:
            carriers[key] = index
            if estimate.kwh is None:
                status = "not estimable"
            elif not hit:
                status = "not quantified"
            else:
                status = "quantified"
        stated = (status == "quantified" and len(credited) < len(zones)) or status == "not quantified"
        views.append(SavingView(estimate, status, credited if stated else (), carriers.get(key, index)))
    return views


def _zones(estimate: SavingEstimate) -> dict[str, float]:
    """Zone-standby inputs: each zone asked about, with its unscheduled teaching area."""
    if estimate.measure != "zone_standby":
        return {}
    rows = cast("list[dict[str, Any]]", estimate.inputs.get("zones") or [])
    return {str(z["zone"]): float(z.get("unscheduled_area_m2") or 0.0) for z in rows}


def _credits(estimate: SavingEstimate, finding: Finding, credited: tuple[str, ...]) -> bool:
    """Whether a zone-standby estimate credits any of the finding's faults or zones."""
    rows = cast("list[dict[str, Any]]", estimate.inputs.get("zones") or [])
    faults = {str(z["fault"]) for z in rows if str(z["zone"]) in credited}
    return bool(faults & set(finding.fault_ids)) or bool(set(credited) & set(finding.entity_ids))
