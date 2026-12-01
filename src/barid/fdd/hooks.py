"""Fault detection's post-build hooks, which the store registry names by string.

Each runs the same code as ``barid fdd run --store``, so a bundle holds exactly the faults a
user running that command would get.
"""

from __future__ import annotations

from barid.fdd.cli import run as fdd_run
from barid.paths import BuildContext
from barid.schema import Label
from barid.store import count_rows

__all__ = ["detect_campus_faults", "detect_hotel_faults"]


def _faults(ctx: BuildContext) -> dict[str, int]:
    return {"Fault": count_rows(ctx.work_dir, f"MATCH (f:{Label.FAULT}) RETURN count(f) AS n")}


def detect_campus_faults(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook 2: ``barid fdd run --store <work dir>`` over the campus streams."""
    fdd_run(store=ctx.work_dir, series=ctx.timeseries_dir)
    return _faults(ctx)


def detect_hotel_faults(ctx: BuildContext) -> dict[str, int]:
    """``barid fdd run --store <work dir> --weather-aware`` over the hotel streams.

    The hotel's guest rooms are judged by their expected use; its findings carry a kWh
    estimate wherever a unit has its own chilled-water meter.
    """
    fdd_run(store=ctx.work_dir, series=ctx.timeseries_dir, weather_aware=True)
    return _faults(ctx)
