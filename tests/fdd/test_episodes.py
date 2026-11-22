"""Persistence, episodes, fault cases and the deterministic severity score."""

from __future__ import annotations

import pandas as pd
import pytest

from barid.fdd.episodes import (
    Episode,
    alarm_mask,
    find_episodes,
    group_cases,
    severity_level,
    severity_score,
)

STEP = pd.Timedelta(minutes=1)


def _mask(pattern: str) -> pd.Series:
    index = pd.date_range("2026-06-01 08:00", periods=len(pattern), freq="min", tz="Asia/Qatar")
    return pd.Series([c == "1" for c in pattern], index=index)


def test_short_runs_are_transients_and_long_runs_are_episodes() -> None:
    condition = _mask("0110011110")
    excess = pd.Series([0, 1, 2, 0, 0, 1, 2, 3, 4, 0], index=condition.index, dtype=float)
    episodes = find_episodes(condition, excess, STEP, persistence_min=3)
    assert len(episodes) == 1
    episode = episodes[0]
    assert episode.start == condition.index[5]
    assert episode.end == condition.index[8]
    assert episode.detected_at == condition.index[7]
    assert episode.minutes == 4
    assert episode.excess == pytest.approx(2.5)
    assert episode.peak == 4


def test_alarm_is_active_only_after_the_persistence_delay() -> None:
    condition = _mask("011110")
    assert alarm_mask(condition, STEP, persistence_min=3).tolist() == [False, False, False, True, True, False]


def test_missing_samples_break_persistence() -> None:
    condition = _mask("11111").astype(object)
    condition.iloc[2] = None
    excess = pd.Series(1.0, index=condition.index)
    assert find_episodes(condition, excess, STEP, persistence_min=3) == []


def test_persistence_counts_time_not_samples() -> None:
    index = pd.date_range("2026-06-01", periods=3, freq="h", tz="UTC")
    condition = pd.Series([False, True, False], index=index)
    episodes = find_episodes(condition, pd.Series(1.0, index=index), pd.Timedelta(hours=1), 60)
    assert len(episodes) == 1
    assert episodes[0].minutes == 60


def _episode(day: int, minutes: float = 60.0, excess: float = 1.0) -> Episode:
    start = pd.Timestamp(f"2026-06-{day:02d} 08:00", tz="Asia/Qatar")
    return Episode(start, start + pd.Timedelta(minutes=minutes - 1), start, minutes, excess, excess * 2)


def test_recurring_episodes_form_one_case_until_a_long_gap() -> None:
    cases = group_cases([_episode(3), _episode(1, excess=3.0), _episode(20)], pd.Timedelta(days=7))
    assert [len(c.episodes) for c in cases] == [2, 1]
    first = cases[0]
    assert first.first_seen.day == 1
    assert first.last_seen.day == 3
    assert first.detected_at.day == 1
    assert first.active_minutes == 120
    assert first.days == 2
    assert first.magnitude == pytest.approx(2.0)
    assert first.peak == 6.0


def test_severity_is_bounded_monotone_and_deterministic() -> None:
    small_short = severity_score(0.5, 4.0, 60)
    big_short = severity_score(4.0, 4.0, 60)
    big_long = severity_score(4.0, 4.0, 60 * 200)
    assert 0 <= small_short < big_short < big_long == 1.0
    assert severity_score(0.5, 4.0, 60) == small_short
    assert severity_score(1.0, 0.0, 0) == 0.5


@pytest.mark.parametrize(
    ("score", "level"), [(0.9, "critical"), (0.75, "critical"), (0.6, "high"), (0.3, "medium"), (0.1, "low")]
)
def test_severity_levels(score: float, level: str) -> None:
    assert severity_level(score) == level
