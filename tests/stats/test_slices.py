"""The slice labels: season by calendar month, weekend as Friday and Saturday, calendar facts as given."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from barid.stats.slices import SLICES, Slice, label_days, rate_by_slice

D = dt.date


def test_seasons_partition_the_year() -> None:
    days = [D(2025, m, 15) for m in range(1, 13)]
    labels = label_days(days)
    seasons = labels[[Slice.SUMMER, Slice.SHOULDER, Slice.WINTER]]
    assert (seasons.sum(axis=1) == 1).all()
    assert labels.loc[D(2025, 7, 15), Slice.SUMMER]
    assert labels.loc[D(2025, 5, 15), Slice.SHOULDER]
    assert labels.loc[D(2025, 12, 15), Slice.WINTER]
    assert labels.loc[D(2025, 3, 15), Slice.WINTER]
    assert labels.loc[D(2025, 10, 15), Slice.SHOULDER]


def test_weekend_is_friday_and_saturday() -> None:
    week = [D(2025, 6, 2) + dt.timedelta(days=i) for i in range(7)]  # Monday to Sunday
    weekend = label_days(week)[Slice.WEEKEND]
    assert list(weekend) == [False, False, False, False, True, True, False]


def test_calendar_facts_are_taken_as_given_and_slices_overlap() -> None:
    labels = label_days([D(2025, 3, 7), D(2025, 3, 8)], ramadan=[D(2025, 3, 7)], holidays=[D(2025, 3, 8)])
    assert list(labels.columns) == [str(s) for s in SLICES]
    assert labels.loc[D(2025, 3, 7), [Slice.RAMADAN, Slice.WEEKEND, Slice.WINTER]].all()
    assert labels.loc[D(2025, 3, 8), Slice.HOLIDAY]
    assert not labels.loc[D(2025, 3, 8), Slice.RAMADAN]


def test_rate_by_slice_counts_days_and_events_and_never_invents_a_rate() -> None:
    days = [D(2025, 7, 1), D(2025, 7, 2), D(2025, 12, 1)]
    labels = label_days(days)
    event = pd.Series([True, False, True], index=labels.index)
    counts = rate_by_slice(labels, event)
    assert (counts["all"].days, counts["all"].events) == (3, 2)
    assert (counts[Slice.SUMMER].days, counts[Slice.SUMMER].events) == (2, 1)
    assert counts[Slice.SUMMER].rate == 0.5
    assert counts[Slice.RAMADAN].rate is None


def test_days_the_event_does_not_cover_are_left_out() -> None:
    labels = label_days([D(2025, 7, 1), D(2025, 7, 2)])
    event = pd.Series([True], index=labels.index[:1])
    assert rate_by_slice(labels, event)["all"].days == 1
