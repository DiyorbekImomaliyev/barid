"""The twin previews as a person reads them: what the store holds, and the terminal's tables.

The store build writes a ``TwinPreview`` node for every open card and measured intervention
(:mod:`barid.live.whatif`), so reading what the twin said needs neither the twin nor its
imports: :func:`read_stored` finds the previews behind a card, work order, intervention or
decision through the catalogue query ``agent_whatif_preview``, and :func:`describe` and
:func:`summary` lay a preview out, whether it was stored at build or computed now. Every table
says "twin preview (simulated)": a preview is a simulation, never a measured saving.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from rich.table import Table

from barid.catalog import Catalog
from barid.schema import Label
from barid.store import open_store, run

__all__ = [
    "LABEL",
    "STORES",
    "Site",
    "as_site",
    "describe",
    "read_stored",
    "stored_previews",
    "stored_view",
    "summary",
]

Site = Literal["campus", "hotel"]

LABEL = "twin preview"
STORES: dict[Site, str] = {"campus": "qa-doh-campus.rl", "hotel": "qa-doh-hotel.rl"}
"""The committed store of each site, under ``stores/``."""

_QUERY = "agent_whatif_preview"
_BY_ID = f"MATCH (p:`{Label.TWIN_PREVIEW}`) WHERE p.id IN $ids RETURN properties(p) AS p"
_ALL = f"MATCH (p:`{Label.TWIN_PREVIEW}`) RETURN properties(p) AS p ORDER BY p.target, p.id LIMIT 10000"
_COMFORT = (
    ("hours_out_before", "comfort_hours_before"),
    ("hours_out_after", "comfort_hours_after"),
    ("humid_before", "humid_hours_before"),
    ("humid_after", "humid_hours_after"),
)


def as_site(name: str) -> Site:
    """``campus`` or ``hotel``, checked."""
    if name == "campus":
        return "campus"
    if name == "hotel":
        return "hotel"
    msg = f"a site is campus or hotel, not {name!r}"
    raise ValueError(msg)


def _plain(value: Any) -> Any:
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, list):
        return [_plain(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
    return value


def stored_view(props: Mapping[str, Any]) -> dict[str, Any]:
    """A stored ``TwinPreview`` node in the shape :func:`describe` reads, saying where it came from."""
    p = {str(k): _plain(v) for k, v in props.items()}
    start, end = dt.date.fromisoformat(p["window_start"]), dt.date.fromisoformat(p["window_end"])
    view: dict[str, Any] = {
        "kind": LABEL,
        **p,
        "simulated": True,
        "title": str(p.get("title", "")).removeprefix(f"{LABEL.capitalize()}: "),
        "window": {"start": p["window_start"], "end": p["window_end"], "days": (end - start).days + 1},
        "stored": True,
        "source": f"stored at build, as of {p['as_of']}",
    }
    comfort = {key: p[name] for key, name in _COMFORT if p.get(name) is not None}
    if comfort:
        view["comfort"] = comfort
    return view


def stored_previews(db: Any, catalog: Catalog, target: str | None = None) -> list[dict[str, Any]]:
    """The previews the store holds for ``target`` (a card, work order, intervention or decision),
    or every one it holds when ``target`` is None; newest first for one target."""
    if target is None:
        return [stored_view(r["p"]) for r in db.execute(_ALL).fetchall()]
    ids = [str(r["preview"]) for r in run(db, catalog.get(_QUERY), {"id": target, "limit": 50})]
    if not ids:
        return []
    found = {str(r["p"]["id"]): r["p"] for r in db.execute(_BY_ID, {"ids": ids}).fetchall()}
    return [stored_view(found[i]) for i in ids if i in found]


def read_stored(store: Path, root: Path, target: str | None = None) -> list[dict[str, Any]]:
    """:func:`stored_previews` on a store opened read-only (none when the store does not exist)."""
    if not store.exists():
        return []
    db = open_store(store, read_only=True)
    try:
        return stored_previews(db, Catalog.load(root / "queries"), target)
    finally:
        db.close()


def _kwh_text(value: float) -> str:
    return f"{value:,.0f} kWh" if value >= 0 else f"{-value:,.0f} kWh more used"


def describe(preview: Mapping[str, Any], *, source: str | None = None) -> Table:
    """A short table of one preview for the terminal, labelled a twin preview."""
    table = Table(
        title=f"Twin preview (simulated): {preview['target']}",
        title_justify="left",
        show_header=False,
        box=None,
        padding=(0, 2, 0, 0),
    )
    table.add_column(style="bold")
    table.add_column(overflow="fold")
    table.add_row("Card", str(preview["title"]))
    table.add_row("Fix", str(preview.get("remedy_text") or str(preview["remedy"]).replace("_", " ")))
    window = preview.get("window")
    if window:
        line = f"{window['start']} to {window['end']} ({window['days']} days), as known on {preview['as_of']}"
        if preview.get("problem"):
            line += f"; the problem {preview['problem']}"
        table.add_row("Window", line)
    if preview.get("kwh") is not None:
        table.add_row(
            "Electricity",
            f"{_kwh_text(preview['kwh'])} over the window "
            f"({preview['kwh_low']:,.0f} to {preview['kwh_high']:,.0f} across the weather runs); "
            f"chilled water {preview['kwh_th']:,.0f} kWh_th, building {preview['building_kwh']:,.0f} kWh",
        )
        comfort: Mapping[str, Any] = preview.get("comfort") or {}
        if "hours_out_before" in comfort:
            line = (
                f"occupied hours out of band {comfort['hours_out_before']} before, "
                f"{comfort['hours_out_after']} after"
            )
            if "zones" in comfort:
                line += f", in {comfort['zones']} zones"
            if "humid_before" in comfort:
                cap = "the RH cap"
                if "humidity_cap_pct" in comfort:
                    cap = f"{comfort['humidity_cap_pct']:.0f} % RH"
                line += f"; hours above {cap} {comfort['humid_before']} before, "
                line += f"{comfort['humid_after']} after"
            table.add_row("Comfort", line)
    if preview.get("measured"):
        m = preview["measured"]
        table.add_row(
            "Measured",
            f"M&V on {m['meter']}: {m['saved_kwh']:,.0f} {m['unit']} "
            f"({m['ci_low']:,.0f} to {m['ci_high']:,.0f})",
        )
    colour = {"pass": "green", "refused": "red"}.get(str(preview["verdict"]), "yellow")
    table.add_row("Guard", f"[{colour}]{str(preview['verdict']).replace('_', ' ')}[/]: {preview['reason']}")
    if source:
        table.add_row("Source", source)
    return table


def summary(site: str, rows: Sequence[tuple[Mapping[str, Any], str]]) -> Table:
    """One line per preview of a store: electricity, range, comfort hours, verdict, and where it came from."""
    table = Table(
        title=f"Twin previews (simulated): {site}",
        title_justify="left",
        caption="Comfort h and Humid h: occupied zone-hours out of band, summed over zones, before → after.",
        caption_justify="left",
    )
    # Ids fold onto a second line rather than lose their end; figures never wrap.
    table.add_column("Card or intervention", justify="left", overflow="fold")
    for name in ("kWh", "Range", "Comfort h", "Humid h"):
        table.add_column(name, justify="right", no_wrap=True)
    table.add_column("Guard", justify="left", no_wrap=True)
    table.add_column("Source", justify="left", overflow="fold")
    for p, source in rows:
        comfort: Mapping[str, Any] = p.get("comfort") or {}
        has = p.get("kwh") is not None
        out = "hours_out_before" in comfort
        table.add_row(
            str(p["target"]),
            f"{p['kwh']:,.0f}" if has else "",
            f"{p['kwh_low']:,.0f} to {p['kwh_high']:,.0f}" if has else "",
            f"{comfort['hours_out_before']:,} → {comfort['hours_out_after']:,}" if out else "",
            f"{comfort['humid_before']:,} → {comfort['humid_after']:,}" if "humid_before" in comfort else "",
            str(p["verdict"]).replace("_", " "),
            source,
        )
    return table
