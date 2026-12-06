"""``previews.json``: the twin preview of each open card, for the Review screen.

The store build writes a ``TwinPreview`` node for every open card and every measured
intervention (:mod:`barid.live.whatif`); this file carries them beside the graph, keyed by the
card or intervention they preview, so Review shows the figure without running the twin. Every
number is copied from the node unchanged. A preview is a simulation: the file and every entry
say so (``kind: "twin preview"``, ``simulated: true``), and none is an Outcome.

A store with no preview (one built before previews existed) exports no file.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import relate

from barid.schema import Label, Rel

__all__ = ["FILENAME", "FORMAT", "previews_json", "read_previews"]

FORMAT = "barid-previews/1"
"""Bumped when the explorer must read ``previews.json`` differently."""
FILENAME = "previews.json"

_FIELDS = (
    "id",
    "title",
    "as_of",
    "window_start",
    "window_end",
    "remedy",
    "verdict",
    "reason",
    "kwh",
    "kwh_low",
    "kwh_high",
    "kwh_th",
    "building_kwh",
    "comfort_hours_before",
    "comfort_hours_after",
    "humid_hours_before",
    "humid_hours_after",
    "refused_zones",
    "in_force",
    "method",
    "digest",
)
_PREVIEWS = (
    f"MATCH (p:`{Label.TWIN_PREVIEW}`)-[:`{Rel.PREVIEWS}`]->(t) "
    f"RETURN t.id AS target, labels(t) AS labels, {', '.join(f'p.{f} AS {f}' for f in _FIELDS)} "
    "ORDER BY target, id LIMIT 10000"
)


def _plain(value: Any) -> Any:
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return value


def read_previews(db: relate.Connection) -> dict[str, dict[str, Any]]:
    """Every preview in the store by the id of what it previews (``db`` is only read)."""
    previews: dict[str, dict[str, Any]] = {}
    for row in db.execute(_PREVIEWS).fetchall():
        entry = {f: _plain(row[f]) for f in _FIELDS if row[f] is not None}
        target = Label.INTERVENTION if Label.INTERVENTION in row["labels"] else Label.INBOX_ITEM
        previews[str(row["target"])] = {"kind": "twin preview", "simulated": True, "of": target.value} | entry
    return previews


def previews_json(db: relate.Connection) -> bytes | None:
    """The ``previews.json`` bytes, or None when the store holds no preview."""
    previews = read_previews(db)
    if not previews:
        return None
    body = {
        "format": FORMAT,
        "kind": "twin preview",
        "simulated": True,
        "note": (
            "What the twin says each fix would do over the window, before anyone decides: a simulation, "
            "not a measured saving. kWh is electricity: chilled water at the plant's kW/TR plus the "
            "buildings' own meters."
        ),
        "previews": previews,
    }
    return (json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
