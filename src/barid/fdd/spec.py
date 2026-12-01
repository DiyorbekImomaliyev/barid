"""What a rule is: its identity, the roles it needs, and the shape of its verdict.

Kept apart from the conditions so the campus rules (:mod:`barid.fdd.rules`) and the hotel
rules (:mod:`barid.fdd.hotel_rules`) share one contract without importing each other.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

import pandas as pd

from barid.fdd.config import FddConfig
from barid.fdd.episodes import FaultCase
from barid.schema import Label

__all__ = [
    "Condition",
    "Diagnosis",
    "Explain",
    "RuleInput",
    "RuleSpec",
    "Verdict",
    "mappings",
    "verdict",
]


class Diagnosis(StrEnum):
    """The fault class a rule points to. Used to score diagnoses, not only detections."""

    COOLING_CAPACITY = "cooling_capacity"
    COOLING_VALVE_LEAK = "cooling_valve_leak"
    COOLING_VALVE_STUCK = "cooling_valve_stuck"
    OA_DAMPER = "oa_damper"
    TEMPERATURE_SENSOR = "temperature_sensor"
    SCHEDULE = "schedule"
    OVERCOOLING = "overcooling"
    VAV_DAMPER = "vav_damper"
    LOW_DELTA_T = "low_delta_t"
    SETBACK = "setback"
    SIMULTANEOUS_HEATING_COOLING = "simultaneous_heating_cooling"
    HUMIDITY = "humidity"
    INTERLOCK = "interlock"
    COMFORT = "comfort"
    METERING = "metering"


@dataclass(frozen=True, slots=True)
class RuleInput:
    """Bound streams (columns named by role, SI units, regular index) and static context."""

    frame: pd.DataFrame
    params: Mapping[str, object]
    config: FddConfig
    step: pd.Timedelta

    def __getitem__(self, role: str) -> pd.Series:
        return pd.Series(self.frame[role], index=self.frame.index, dtype=float)

    def get(self, role: str) -> pd.Series | None:
        if role not in self.frame.columns:
            return None
        series = self[role]
        return series if bool(series.notna().to_numpy().any()) else None

    def number(self, key: str, default: float) -> float:
        value = self.params.get(key)
        return float(str(value)) if value is not None else default

    def items(self, key: str) -> list[Mapping[str, object]]:
        return mappings(self.params, key)

    def text(self, key: str, default: str) -> str:
        value = self.params.get(key)
        return str(value) if value else default


@dataclass(frozen=True, slots=True)
class Verdict:
    evaluable: pd.Series
    condition: pd.Series
    excess: pd.Series


Condition = Callable[[RuleInput], Verdict]
Explain = Callable[[Mapping[str, object], FddConfig, FaultCase], str]
"""Context for one fault case's note, from the binding's params (which schedule applied, and how)."""


def mappings(params: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    """The mappings listed under ``key`` (a binding returns lists of maps for slots, terms, uses)."""
    value = params.get(key)
    if not isinstance(value, Sequence) or isinstance(value, str):
        return []
    return [item for item in value if isinstance(item, Mapping)]  # pyright: ignore[reportUnknownVariableType]


def verdict(evaluable: pd.Series, excess: pd.Series, *, also: pd.Series | None = None) -> Verdict:
    """A verdict from the samples a rule could judge and how far each one is past its threshold."""
    evaluable = evaluable.fillna(False).astype(bool) & excess.notna()
    condition = evaluable & (excess > 0)
    if also is not None:
        condition &= also.fillna(False).astype(bool)
    return Verdict(evaluable=evaluable, condition=condition, excess=excess.where(condition, 0.0))


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """A rule's identity, its roles, and how its result reads to a person."""

    id: str
    code: str
    title: str
    equipment: Label
    diagnosis: Diagnosis
    source: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    unit: str
    scale: float
    """Excess (in ``unit``) that counts as fully severe."""
    symptom: str
    causes: tuple[str, ...]
    condition: Condition
    repairs: tuple[str, ...] = ()
    """The repair of each cause, in the order of ``causes`` (most likely first), as an instruction
    to a technician; ``{place}`` stands where the card puts the place's name."""
    explain: Explain | None = None
    """Adds case-specific context to the fault note; rules without one need none."""
    safety_floor: bool = False
    """The rule guards humidity, a comfort limit or safety: feedback may lower its findings' rank,
    never hide them. The rule file's front matter declares the same flag."""
    default: bool = True
    """Runs when no rule is named. A rule held back runs only when asked for by id."""
    expected_use: frozenset[str] = frozenset()
    """Expected-use states (``agent_expected_use``) the rule judges inside; empty when it needs none."""
    persists_for: Callable[[FddConfig], float] | None = None
    """How long (minutes) the condition must hold to be a fault, when the rule needs other than APAR's."""

    @property
    def roles(self) -> tuple[str, ...]:
        return self.required + self.optional

    def persistence(self, config: FddConfig) -> float:
        return self.persists_for(config) if self.persists_for is not None else config.apar.persistence_min
