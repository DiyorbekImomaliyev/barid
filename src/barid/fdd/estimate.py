"""Screening estimates of the chilled water a fault case cost, from the meter on its own branch.

Only equipment with its own chilled-water meter gets a number: the meter's use in the case's
flagged hours, less what the same meter used in the same local hours over the 28 days before
the case began. The median of those hours is the central baseline; the 75th and 25th
percentiles give the low and high ends. Each flagged hour counts once, and the sum is clamped
at zero. Weather differences between the case and the 28 days before it are not modelled,
which is one reason these are estimates, not measurements: only M&V (:mod:`barid.mv`) turns a
saving into a measured one.

A guest-room finding gets none. No meter sees one room, and a guest-room fault can move load
between branches with opposite signs (with the PMS link down, the corridor unit treats more
air while the risers carry less), so a share of a riser meter would mislead.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import numpy as np
import pandas as pd

from barid.fdd.context import local_index
from barid.fdd.engine import Estimate, FaultRecord
from barid.fdd.series import MissingStreamError, SeriesSource

__all__ = ["BASELINE_DAYS", "estimate_case", "with_estimates"]

BASELINE_DAYS = 28


def _flagged_hours(record: FaultRecord) -> pd.DatetimeIndex:
    hours: set[pd.Timestamp] = set()
    for episode in record.case.episodes:
        hours.update(pd.date_range(episode.start.floor("h"), episode.end.floor("h"), freq="h"))
    return pd.DatetimeIndex(sorted(hours))


def estimate_case(record: FaultRecord, meter: pd.Series, tz: str) -> Estimate | None:
    """The chilled water above the meter's same-hour baseline over a case's flagged hours."""
    if record.meter is None:
        return None
    hourly = meter.dropna()
    flagged = pd.DatetimeIndex(_flagged_hours(record).intersection(pd.DatetimeIndex(hourly.index)))
    if not len(flagged):
        return None
    local = local_index(pd.DatetimeIndex(hourly.index), tz)
    begin = local_index(pd.DatetimeIndex([record.case.first_seen]), tz)[0].normalize()
    window = (local >= begin - pd.Timedelta(days=BASELINE_DAYS)) & (local < begin)
    before = pd.Series(hourly.to_numpy()[window], index=local[window].hour)
    if before.empty:
        return None
    hours = local_index(flagged, tz).hour
    use = hourly.reindex(flagged).to_numpy()
    totals: dict[float, float] = {}
    for q in (0.25, 0.5, 0.75):
        base = before.groupby(level=0).quantile(q).reindex(hours).to_numpy()
        totals[q] = max(float(np.nansum(use - base)), 0.0)
    return Estimate(
        kwh=round(totals[0.5], 1),
        low_kwh=round(totals[0.75], 1),
        high_kwh=round(totals[0.25], 1),
        meter=record.meter,
        hours=len(flagged),
        method=(
            f"screening estimate on simulated data: {record.meter} over the {len(flagged)} flagged hours, "
            f"less the median of the same local hours in the {BASELINE_DAYS} days before the case "
            "(25th-75th percentile baselines give the range)"
        ),
    )


def with_estimates(records: Sequence[FaultRecord], source: SeriesSource, tz: str) -> list[FaultRecord]:
    """``records`` with an estimate on each one whose equipment has its own meter."""
    meters: dict[str, pd.Series | None] = {}
    out: list[FaultRecord] = []
    for record in records:
        if record.meter is None:
            out.append(record)
            continue
        if record.meter not in meters:
            try:
                meters[record.meter] = source.load([record.meter]).iloc[:, 0]
            except MissingStreamError:
                meters[record.meter] = None
        series = meters[record.meter]
        found = estimate_case(record, series, tz) if series is not None else None
        out.append(replace(record, estimate=found))
    return out
