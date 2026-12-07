"""The days a store's data covers, and so what "today" is for a session recorded against it.

The campus ships as two stores of one simulated world: an end-2025 snapshot, which the
recorded sessions are verified against, and the campus through 2026-10-31, where the work
orders those sessions led to are measured. A session's ``as_of`` is the snapshot's last day,
distinct from ``created_at`` (when it was recorded), and a work order in the approvals file
has happened in a store only if its date is within that store's horizon.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import relate

from barid.catalog import Catalog

__all__ = ["Horizon", "store_horizon", "store_instant"]


@dataclass(frozen=True, slots=True)
class Horizon:
    """First and last day of the store's daily energy profiles."""

    first_day: dt.date
    last_day: dt.date


def store_horizon(db: relate.Connection, catalog: Catalog) -> Horizon | None:
    """The store's horizon, or None for a store without daily profiles."""
    rows = db.execute(catalog.get("agent_store_horizon").statement).fetchall()
    if not rows or rows[0]["first_day"] is None or rows[0]["last_day"] is None:
        return None
    return Horizon(
        dt.date.fromisoformat(str(rows[0]["first_day"])), dt.date.fromisoformat(str(rows[0]["last_day"]))
    )


_TZ = "MATCH (s:Site) WHERE s.tz IS NOT NULL RETURN s.tz AS tz ORDER BY s.id LIMIT 1"


def store_instant(db: relate.Connection, catalog: Catalog) -> dt.datetime | None:
    """The store's "now": the midnight after its last day of data, in its site's time zone.

    A build reads memory and stamps cards as of this instant, never the clock, so a store built
    twice from one source is the same store. None for a store without daily profiles.
    """
    horizon = store_horizon(db, catalog)
    if horizon is None:
        return None
    rows = db.execute(_TZ).fetchall()
    zone = ZoneInfo(str(rows[0]["tz"])) if rows else dt.UTC
    return dt.datetime.combine(horizon.last_day + dt.timedelta(days=1), dt.time(), tzinfo=zone)
