"""From a per-sample rule verdict to fault episodes, fault cases and a severity score.

A rule says, sample by sample, whether its condition holds. That verdict is noisy, so it
becomes a fault only when it persists (APAR's persistence delay). Persistent runs are
*episodes*; episodes of one rule on one unit that recur within ``case_gap`` are one *case*,
which is what the graph stores as a ``Fault`` node. Severity is computed here, from the
size of the violation and how long it lasted, so it is reproducible and never comes from a
model.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
import pandas as pd

from barid.fdd.modes import step_minutes

__all__ = [
    "Episode",
    "FaultCase",
    "alarm_mask",
    "find_episodes",
    "group_cases",
    "severity_level",
    "severity_score",
]

_DURATION_SATURATION_HOURS = 168.0
"""Active fault time at which the duration term of the severity score reaches 1 (a week)."""

SEVERITY_LEVELS: tuple[tuple[float, str], ...] = ((0.75, "critical"), (0.5, "high"), (0.25, "medium"))


@dataclass(frozen=True, slots=True)
class Episode:
    """One persistent run of a rule condition."""

    start: pd.Timestamp
    """First sample of the run: when the condition was first observed."""
    end: pd.Timestamp
    """Last sample of the run (inclusive)."""
    detected_at: pd.Timestamp
    """When the run had lasted the persistence delay, i.e. when an alarm would be raised."""
    minutes: float
    excess: float
    """Median amount by which the condition exceeded its threshold, in the rule's unit."""
    peak: float


@dataclass(frozen=True, slots=True)
class FaultCase:
    """Recurring episodes of one rule on one piece of equipment."""

    episodes: tuple[Episode, ...]

    @property
    def first_seen(self) -> pd.Timestamp:
        return self.episodes[0].start

    @property
    def last_seen(self) -> pd.Timestamp:
        return self.episodes[-1].end

    @property
    def detected_at(self) -> pd.Timestamp:
        return self.episodes[0].detected_at

    @property
    def active_minutes(self) -> float:
        return sum(e.minutes for e in self.episodes)

    @property
    def days(self) -> int:
        return len({e.start.date() for e in self.episodes} | {e.end.date() for e in self.episodes})

    @property
    def magnitude(self) -> float:
        """Duration-weighted mean excess over the case."""
        return sum(e.excess * e.minutes for e in self.episodes) / self.active_minutes

    @property
    def peak(self) -> float:
        return max(e.peak for e in self.episodes)


def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Run id (0 outside runs), position within the run and run length, per sample."""
    n = len(mask)
    previous = np.zeros(n, dtype=bool)
    previous[1:] = mask[:-1]
    starts = mask & ~previous
    run_id = np.where(mask, np.cumsum(starts), 0)
    positions = np.arange(n)
    run_start = np.maximum.accumulate(np.where(starts, positions, 0))
    position = np.where(mask, positions - run_start, -1)
    lengths = np.bincount(run_id, minlength=int(run_id.max(initial=0)) + 1)
    lengths[0] = 0
    return run_id, position, lengths[run_id]


def _samples_needed(step: pd.Timedelta, persistence_min: float) -> int:
    return max(1, math.ceil(persistence_min / step_minutes(step)))


def alarm_mask(condition: pd.Series, step: pd.Timedelta, persistence_min: float) -> pd.Series:
    """True wherever an alarm is active: inside a run, once it has lasted the persistence delay."""
    mask = condition.fillna(False).to_numpy(dtype=bool)
    _, position, _ = _runs(mask)
    return pd.Series(position >= _samples_needed(step, persistence_min) - 1, index=condition.index)


def find_episodes(
    condition: pd.Series, excess: pd.Series, step: pd.Timedelta, persistence_min: float
) -> list[Episode]:
    """Runs of ``condition`` that last at least ``persistence_min``.

    The index must be a regular grid at ``step`` (sources reindex onto one), so a gap in the
    data is a run of non-evaluable samples and correctly breaks persistence.
    """
    mask = condition.fillna(False).to_numpy(dtype=bool)
    _, position, length = _runs(mask)
    needed = _samples_needed(step, persistence_min)
    values = excess.to_numpy(dtype=float)
    times = pd.DatetimeIndex(condition.index)

    def at(i: int) -> pd.Timestamp:
        return cast(pd.Timestamp, times[i])

    episodes: list[Episode] = []
    for start in np.flatnonzero((position == 0) & (length >= needed)).tolist():
        count = int(length[start])
        run = values[start : start + count]
        episodes.append(
            Episode(
                start=at(start),
                end=at(start + count - 1),
                detected_at=at(start + needed - 1),
                minutes=count * step_minutes(step),
                excess=float(np.median(run)),
                peak=float(run.max()),
            )
        )
    return episodes


def group_cases(episodes: Sequence[Episode], gap: dt.timedelta) -> list[FaultCase]:
    """Merge episodes that recur within ``gap`` of the previous one into fault cases."""
    cases: list[FaultCase] = []
    current: list[Episode] = []
    for episode in sorted(episodes, key=lambda e: e.start):
        if current and episode.start - current[-1].end > gap:
            cases.append(FaultCase(tuple(current)))
            current = []
        current.append(episode)
    if current:
        cases.append(FaultCase(tuple(current)))
    return cases


def severity_score(magnitude: float, scale: float, active_minutes: float) -> float:
    """Deterministic severity in [0, 1]: half size of the violation, half its duration.

    ``scale`` is the excess (in the rule's unit) that counts as fully severe. Duration enters
    on a log scale that saturates after a week of active fault time: the duration term is
    about 0.14 for one hour and 0.72 for a 40-hour working week.
    """
    size = min(1.0, max(0.0, magnitude / scale)) if scale > 0 else 1.0
    hours = max(0.0, active_minutes) / 60.0
    duration = min(1.0, math.log1p(hours) / math.log1p(_DURATION_SATURATION_HOURS))
    return round(0.5 * size + 0.5 * duration, 3)


def severity_level(score: float) -> str:
    """Bucket a severity score for display: critical, high, medium or low."""
    for floor, name in SEVERITY_LEVELS:
        if score >= floor:
            return name
    return "low"
