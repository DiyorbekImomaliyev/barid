"""Gulf calendar: known Ramadan and Eid dates, Qatar holidays, the weekend and the work ban."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from barid.features import QATAR, calendar_frame, hijri_date, islamic_year, outdoor_work_ban, public_holidays
from barid.features.calendar import us_region


def test_ramadan_2025_matches_the_announced_dates() -> None:
    year = islamic_year(1446)
    assert year.ramadan_start == dt.date(2025, 3, 1)
    assert year.eid_al_fitr == dt.date(2025, 3, 30)
    assert year.eid_al_adha == dt.date(2025, 6, 6)
    assert year.confirmed == {"ramadan_start", "eid_al_fitr", "eid_al_adha"}
    assert len(year.ramadan_days()) == 29


def test_confirmed_date_overrides_umm_al_qura() -> None:
    # Umm al-Qura puts Eid al-Adha 1437 on 11 Sep 2016; Qatar celebrated on 12 Sep.
    assert islamic_year(1437).eid_al_adha == dt.date(2016, 9, 12)


def test_unconfirmed_year_falls_back_to_umm_al_qura() -> None:
    year = islamic_year(1448)
    assert year.confirmed == frozenset()
    assert year.ramadan_start == dt.date(2027, 2, 8)


def test_hijri_date() -> None:
    assert hijri_date(dt.date(2025, 3, 1)) == (1446, 9, 1)


def test_qatar_holidays_use_override_aware_eid() -> None:
    days = public_holidays(QATAR, [2016])
    assert days[dt.date(2016, 9, 12)] == "Eid al-Adha"
    assert dt.date(2016, 9, 11) not in days
    assert days[dt.date(2016, 12, 18)] == "Qatar National Day"
    assert sum(name == "Eid al-Fitr" for name in days.values()) == 3


def test_public_holidays_for_a_us_site() -> None:
    days = public_holidays(us_region("US/Central", "TX"), [2016])
    assert dt.date(2016, 7, 4) in days


def test_work_ban_window() -> None:
    index = pd.DatetimeIndex(
        [
            "2025-05-31 12:00",
            "2025-06-01 09:59",
            "2025-06-01 10:00",
            "2025-07-15 15:29",
            "2025-07-15 15:30",
            "2025-09-15 12:00",
            "2025-09-16 12:00",
        ]
    )
    assert outdoor_work_ban(index).tolist() == [False, False, True, True, False, True, False]


def test_calendar_frame_marks_gulf_context() -> None:
    index = pd.date_range("2025-02-27", "2025-04-02 23:00", freq="h")
    frame = calendar_frame(index)
    by_day = frame.groupby(index.normalize()).first()
    assert not by_day.loc["2025-02-28", "is_ramadan"]
    assert by_day.loc["2025-03-01", "is_ramadan"]
    assert by_day.loc["2025-03-29", "is_ramadan"]
    assert not by_day.loc["2025-03-30", "is_ramadan"]
    assert by_day.loc["2025-03-30":"2025-04-01", "is_eid_al_fitr"].all()
    assert by_day.loc["2025-03-30", "is_holiday"]
    assert bool(by_day["islamic_dates_confirmed"].all())
    # 28 Feb 2025 is a Friday: weekend in Doha, not a workday.
    assert by_day.loc["2025-02-28", "is_weekend"]
    assert not by_day.loc["2025-02-28", "is_workday"]
    assert not by_day.loc["2025-03-02", "is_weekend"]  # Sunday is a working day
    assert not bool(frame["outdoor_work_ban"].any())  # outside the summer season


def test_calendar_frame_converts_aware_timestamps_to_local_time() -> None:
    index = pd.DatetimeIndex(["2025-06-01 07:00"], tz="UTC")  # 10:00 in Doha
    frame = calendar_frame(index)
    assert frame["hour"].iloc[0] == 10
    assert frame["outdoor_work_ban"].iloc[0]


def test_us_region_has_no_islamic_columns() -> None:
    index = pd.date_range("2016-07-02", periods=72, freq="h")
    frame = calendar_frame(index, us_region("US/Central"))
    assert "is_ramadan" not in frame.columns
    assert "outdoor_work_ban" not in frame.columns
    assert frame["is_weekend"].iloc[0]  # Saturday
    assert np.array_equal(frame["is_workday"], ~(frame["is_weekend"] | frame["is_holiday"]))


def test_empty_index() -> None:
    frame = calendar_frame(pd.DatetimeIndex([]))
    assert frame.empty
    assert "is_workday" in frame.columns


@pytest.mark.parametrize("year", [1343, 1500])
def test_table_edges_resolve(year: int) -> None:
    assert islamic_year(year).hijri_year == year
