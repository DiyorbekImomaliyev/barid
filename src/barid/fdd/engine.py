"""Run the rules: bind through the graph, fetch the bound streams, judge, and collect faults.

The engine is the only place the three parts of a rule meet. It knows nothing about any
particular building: the binding query decides what applies where, the series source
supplies the numbers, and the rule decides what is a fault.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import cast

import pandas as pd
import relate

from barid.catalog import Catalog, Query
from barid.fdd.binding import QUERIES, Binding, bind, rule_queries, stream_units
from barid.fdd.config import FddConfig
from barid.fdd.context import local_index
from barid.fdd.episodes import (
    Episode,
    FaultCase,
    find_episodes,
    group_cases,
    severity_level,
    severity_score,
)
from barid.fdd.expected import EXPECTED_USE, ExpectedUse
from barid.fdd.modes import infer_step, step_minutes
from barid.fdd.rules import RuleInput, RuleSpec, rules_for
from barid.fdd.series import MissingStreamError, SeriesSource, to_si

__all__ = [
    "Detection",
    "Estimate",
    "FanCoilCooling",
    "FaultRecord",
    "PeerComparison",
    "RunResult",
    "UnscheduledCooling",
    "detect",
    "evaluate_bindings",
    "fault_records",
    "run_rules",
]


@dataclass(frozen=True, slots=True)
class Detection:
    """A rule's verdict on one piece of equipment over the whole series."""

    binding: Binding
    episodes: tuple[Episode, ...]
    evaluable_minutes: float
    step: pd.Timedelta
    judged: pd.DatetimeIndex | None = None
    """The samples the rule could judge, so a score can count the units it judged."""


@dataclass(frozen=True, slots=True)
class RunResult:
    detections: tuple[Detection, ...]
    no_data: tuple[tuple[Binding, str], ...]
    """Bindings whose streams the source could not supply, with the reason."""
    unbound: tuple[str, ...]
    """Rules that bound to nothing in this graph."""
    start: pd.Timestamp | None
    end: pd.Timestamp | None


@dataclass(frozen=True, slots=True)
class Estimate:
    """A screening estimate of the chilled water a fault case cost (kWh_th), never a measured saving."""

    kwh: float
    low_kwh: float
    high_kwh: float
    meter: str
    hours: int
    """Flagged hours the estimate sums over."""
    method: str


@dataclass(frozen=True, slots=True)
class UnscheduledCooling:
    """The chilled water a zone received in the hours of a case that no class of its rooms covered.

    The zone's floor-area share of each serving unit's own chilled-water meter, summed over those
    hours (kWh_th): what conditioning rooms nobody was timetabled into cost, before any judgment
    of how much of it a standby setting would avoid.
    """

    kwh: float
    hours: int
    meter: str
    """The serving unit's meter (several are joined by ", ")."""
    share: float
    """The zone's share of the floor area its unit serves (summed over units when several serve it)."""


@dataclass(frozen=True, slots=True)
class FanCoilCooling:
    """The cooling a guest room's fan coil delivered in a case's flagged time, by engineering estimate.

    No meter sees one guest room, so it is the fan coil's rated cooling capacity times its
    chilled-water valve position, hour by hour, over the share of each hour the case flagged
    (kWh_th): run time and rating, not a measurement.
    """

    kwh: float
    hours: float
    """Flagged hours with a valve reading; part of an hour counts as that part."""
    fan_coil: str
    capacity_kw: float
    """The fan coil's rated cooling capacity."""
    peers: PeerComparison | None = None
    """What a working control would have used, from rooms in the same state over the same hours."""


@dataclass(frozen=True, slots=True)
class PeerComparison:
    """The cooling a guest-room case could have avoided, against rooms whose control worked.

    Each spell of the case (the guest out, the room unsold or the door open, hours on end) is set
    against rooms of the same kind on other floors whose spell began and ended in the same hours
    with no finding of the rule; the comparison runs on through the hours after it, while a room
    that did set back cools down again. Fan-coil cooling is rating times valve position, scaled so
    the rooms on the riser add up to its meter where one meters them (kWh_th).
    """

    kwh: float | None
    """The median over the peers, summed over the spells compared; None when too few were."""
    low_kwh: float | None
    high_kwh: float | None
    """The middle half of the peers' comparisons (25th and 75th percentiles), summed likewise."""
    spells: int
    """The case's spells."""
    compared: int
    """Spells with enough peers to compare."""
    peers: int
    """The median number of peers a compared spell had."""
    alike: str
    """Which rooms were peers: "same type and side" or "same side" (any type, per kW of rating)."""
    calibration: float | None
    """Metered cooling over the fan coils' rating-times-valve on the riser; None when no meter
    isolates them."""
    meter: str | None
    """The riser meter the calibration reads."""


@dataclass(frozen=True, slots=True)
class FaultRecord:
    """A fault case ready to be written: everything the ``Fault`` node will carry."""

    rule: RuleSpec
    equipment_id: str
    case: FaultCase
    severity: float
    severity_level: str
    status: str
    scenario: str | None = None
    resolved_at: pd.Timestamp | None = None
    """When a resolved case's condition last cleared (the sample after its last episode); None while open."""
    context: str = ""
    """The rule's account of this case in its graph context (e.g. the schedule it was judged by)."""
    meter: str | None = None
    """The chilled-water meter on the equipment's own branch, when the binding names one."""
    estimate: Estimate | None = None
    cooling: UnscheduledCooling | None = None
    """For a zone case: the cooling its unscheduled hours received, when a metered unit serves it."""
    fan_coil: FanCoilCooling | None = None
    """For a guest-room case: the cooling its fan coil delivered in the flagged time (no meter sees it)."""

    @property
    def id(self) -> str:
        prefix = f"{self.scenario}:" if self.scenario else ""
        return f"{prefix}{self.rule.id}:{self.equipment_id}:{self.case.first_seen:%Y%m%dT%H%M}"


def detect(binding: Binding, frame: pd.DataFrame, config: FddConfig) -> Detection:
    """Judge one binding over a frame whose columns are already named by role."""
    step = infer_step(pd.DatetimeIndex(frame.index))
    verdict = binding.rule.condition(RuleInput(frame, binding.params, config, step))
    episodes = find_episodes(verdict.condition, verdict.excess, step, binding.rule.persistence(config))
    minutes = float(verdict.evaluable.sum()) * step_minutes(step)
    judged = pd.DatetimeIndex(frame.index[verdict.evaluable.to_numpy(dtype=bool)])
    return Detection(binding, tuple(episodes), minutes, step, judged)


def _with_expected_use(
    binding: Binding, frame: pd.DataFrame, expected: ExpectedUse, config: FddConfig
) -> Binding:
    params = binding.params
    tz = str(params.get("tz") or config.context.timezone)
    local = local_index(pd.DatetimeIndex(frame.index), tz)
    spaces = params.get("spaces")
    rooms = [str(s) for s in spaces] if isinstance(spaces, Sequence) and not isinstance(spaces, str) else []
    first, last = cast(pd.Timestamp, local.min()), cast(pd.Timestamp, local.max())
    rows = expected.for_spaces(
        rooms, scope=str(params.get("scope") or ""), since=first.date(), until=last.date(), tz=tz
    )
    return replace(binding, params={**params, EXPECTED_USE: rows})


WEATHER_STREAMS: Mapping[str, str] = {"oat_stream": "oat", "wbt_stream": "oa_wbt"}
"""Binding params that name an outdoor-air stream, and the column a weather-aware run gives it."""


class _Weather:
    """Outdoor-air streams, each loaded once per run with its design value."""

    def __init__(self, db: relate.Connection, source: SeriesSource, config: FddConfig) -> None:
        self._db, self._source, self._config = db, source, config
        self._cache: dict[str, tuple[pd.Series, float] | None] = {}

    def stream(self, stream_id: str) -> tuple[pd.Series, float] | None:
        if stream_id not in self._cache:
            self._cache[stream_id] = self._load(stream_id)
        return self._cache[stream_id]

    def _load(self, stream_id: str) -> tuple[pd.Series, float] | None:
        try:
            raw = to_si(self._source.load([stream_id]), stream_units(self._db, [stream_id]))
        except MissingStreamError:
            return None
        series = raw.iloc[:, 0].dropna()
        if series.empty:
            return None
        weather = self._config.weather
        first_year = series[series.index < series.index[0] + pd.Timedelta(days=weather.development_days)]
        return series, float(first_year.quantile(weather.design_quantile))


def _with_weather(binding: Binding, frame: pd.DataFrame, weather: _Weather) -> tuple[Binding, pd.DataFrame]:
    params = dict(binding.params)
    columns: dict[str, pd.Series] = {}
    for key, column in WEATHER_STREAMS.items():
        stream = params.get(key)
        found = weather.stream(str(stream)) if stream else None
        if found is None:
            continue
        series, design = found
        columns[column] = series.reindex(frame.index, method="ffill", tolerance=pd.Timedelta(hours=1))
        params[f"design_{column}_c"] = design
    if not columns:
        return binding, frame
    return replace(binding, params=params), frame.assign(**columns)


def run_rules(
    db: relate.Connection,
    source: SeriesSource,
    config: FddConfig | None = None,
    *,
    rules: Sequence[RuleSpec] | None = None,
    equipment: Sequence[str] | None = None,
    queries: Mapping[str, Query] | None = None,
) -> RunResult:
    """Bind ``rules`` (default: all) in ``db`` and evaluate them over ``source``."""
    config = config or FddConfig()
    selected = tuple(rules) if rules is not None else rules_for()
    bindings = bind(db, selected, queries if queries is not None else rule_queries(), equipment=equipment)
    return evaluate_bindings(db, source, bindings, config, selected=selected)


def evaluate_bindings(
    db: relate.Connection,
    source: SeriesSource,
    bindings: Sequence[Binding],
    config: FddConfig,
    *,
    selected: Sequence[RuleSpec] = (),
) -> RunResult:
    """Judge already-bound rules over ``source``; ``selected`` rules that bound nothing are reported.

    A rule bound to expected-use states gets the intervals of the rooms its binding names
    (``spaces``, read once per ``scope``) over the local dates its streams cover. A
    weather-aware run gives a binding that names outdoor-air streams those streams as columns.
    """
    weather = _Weather(db, source, config) if config.weather.aware else None
    units = stream_units(db, [stream for b in bindings for stream in b.roles.values()])
    expected = (
        ExpectedUse(db, Catalog.load(QUERIES).get(EXPECTED_USE))
        if any(b.rule.expected_use for b in bindings)
        else None
    )
    detections: list[Detection] = []
    no_data: list[tuple[Binding, str]] = []
    start: pd.Timestamp | None = None
    end: pd.Timestamp | None = None
    for binding in bindings:
        try:
            raw = to_si(source.load(list(binding.roles.values())), units)
        except MissingStreamError as err:
            no_data.append((binding, f"missing stream(s): {err.args[0]}"))
            continue
        frame = pd.DataFrame({role: raw[stream] for role, stream in binding.roles.items()}, index=raw.index)
        judged = (
            _with_expected_use(binding, frame, expected, config)
            if expected is not None and binding.rule.expected_use and len(frame.index)
            else binding
        )
        if weather is not None and len(frame.index):
            judged, frame = _with_weather(judged, frame, weather)
        detections.append(detect(judged, frame, config))
        if len(frame.index):
            start = frame.index[0] if start is None else min(start, frame.index[0])
            end = frame.index[-1] if end is None else max(end, frame.index[-1])
    bound = {b.rule.id for b in bindings}
    unbound = tuple(rule.id for rule in selected if rule.id not in bound)
    return RunResult(tuple(detections), tuple(no_data), unbound, start, end)


def fault_records(result: RunResult, config: FddConfig, *, scenario: str | None = None) -> list[FaultRecord]:
    """Group each detection's episodes into cases and grade them.

    A case is ``open`` when it was still recurring within ``case_gap_hours`` of the end of
    the data, ``resolved`` otherwise; a resolved case records when its condition cleared.
    """
    gap = dt.timedelta(hours=config.case_gap_hours)
    records: list[FaultRecord] = []
    for detection in result.detections:
        rule, params = detection.binding.rule, detection.binding.params
        for case in group_cases(detection.episodes, gap):
            score = severity_score(case.magnitude, rule.scale, case.active_minutes)
            recent = result.end is not None and result.end - case.last_seen <= gap
            records.append(
                FaultRecord(
                    rule=rule,
                    equipment_id=detection.binding.equipment_id,
                    case=case,
                    severity=score,
                    severity_level=severity_level(score),
                    status="open" if recent else "resolved",
                    scenario=scenario,
                    resolved_at=None if recent else case.last_seen + detection.step,
                    context=rule.explain(params, config, case) if rule.explain is not None else "",
                    meter=str(params["meter"]) if params.get("meter") else None,
                )
            )
    return records
