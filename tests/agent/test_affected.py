"""agent_affected: what a unit or finding feeds, who uses the rooms it reaches, and what serves a room."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.agent.guard import READ_CYPHER, Guard
from barid.catalog import Catalog
from barid.store import run

REPO = Path(__file__).resolve().parents[2]
STORES = {
    "campus": REPO / "stores" / "qa-doh-campus-2025.rl",
    "campus-2026": REPO / "stores" / "qa-doh-campus.rl",
    "hotel": REPO / "stores" / "qa-doh-hotel.rl",
}
DOWNSTREAM = {
    "BUFFERS",
    "SUPPLIES_ETS",
    "SERVES_BUILDING",
    "CHW_SUPPLIES",
    "HAS_PART",
    "FEEDS",
    "SERVES",
    "HAS_ROOM",
}


@pytest.fixture(scope="module")
def dbs() -> Iterator[dict[str, relate.Connection]]:
    missing = [name for name, path in STORES.items() if not path.exists()]
    if missing:
        pytest.skip(f"stores not built: {missing}")
    connections = {name: relate.connect(str(path), read_only=True) for name, path in STORES.items()}
    yield connections
    for db in connections.values():
        db.close()


@pytest.fixture(scope="module")
def guard() -> Guard:
    return Guard(Catalog.load(REPO / "queries"))


def affected(
    guard: Guard, db: relate.Connection, node: str, since: str, until: str, *, limit: int = 500
) -> list[dict[str, Any]]:
    """Run it as the agent would: through the guard, then the catalogue query."""
    params = {"id": node, "since": since, "until": until, "limit": limit}
    decision = guard.decide(READ_CYPHER, {"statement": "agent_affected", "parameters": params})
    assert decision.allow, decision.reason
    return [dict(r) for r in run(db, guard.queries["agent_affected"], decision.params)]


def _tree(rows: list[dict[str, Any]]) -> None:
    """Start first, then upstream, then downstream, nearest first; each via is an earlier row."""
    seen: set[str] = set()
    order = {"start": 0, "upstream": 1, "downstream": 2}
    assert rows[0]["direction"] == "start" and rows[0]["depth"] == 0 and rows[0]["via"] is None
    assert [(order[r["direction"]], r["depth"]) for r in rows] == sorted(
        (order[r["direction"]], r["depth"]) for r in rows
    )
    for row in rows:
        assert row["via"] is None or row["via"] in seen, row
        seen.add(row["id"])
    assert len(seen) == len(rows)


def test_a_timetable_reaches_the_units_that_follow_it_in_the_window(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    """The Lecture Hall's units run to the teaching timetable until 3 Jan 2026 and to the break setback after."""
    term = affected(guard, dbs["campus-2026"], "QA-DOH-LH:SCHEDULE:teaching", "2025-03-01", "2025-03-07")
    _tree(term)
    units = [r["id"] for r in term if r["depth"] == 1]
    assert units == ["LH-AHU-1", "LH-AHU-2"]
    assert all(r["via"] == "QA-DOH-LH:SCHEDULE:teaching" for r in term if r["depth"] == 1)
    assert {"Zone", "Room"} <= {r["label"] for r in term}
    assert all(r["direction"] in {"start", "downstream"} for r in term)
    later = affected(guard, dbs["campus-2026"], "QA-DOH-LH:SCHEDULE:teaching", "2026-03-01", "2026-03-07")
    assert [r["id"] for r in later] == ["QA-DOH-LH:SCHEDULE:teaching"]


def test_the_ballroom_unit_reaches_its_rooms_and_their_bookings(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    rows = affected(guard, dbs["hotel"], "HTL-AHU-BALL", "2026-09-01", "2026-09-07")
    _tree(rows)
    by_id = {r["id"]: r for r in rows}
    assert [r["id"] for r in rows if r["direction"] == "upstream"] == ["HTL-ETS", "DCP-WB"]
    assert by_id["HTL-BALLROOM"]["via"] == "HTL-L01-BALL"
    assert by_id["HTL-BALLROOM"]["bookings"] == ["EV-BALLROOM-2026-09-06"]
    assert {"HTL-L01-BALL-VAV", "HTL-L01-BALL", "HTL-PREFUNCTION"} <= set(by_id)
    assert all(r["reached"] == len(rows) for r in rows)


def test_a_finding_walks_from_what_it_is_on(guard: Guard, dbs: dict[str, relate.Connection]) -> None:
    rows = affected(
        guard, dbs["hotel"], "guest_room_unrented_setback:HTL-Z1001:20260906T0000", "2026-09-06", "2026-09-06"
    )
    _tree(rows)
    assert rows[0]["id"] == "HTL-Z1001"
    upstream = {r["id"] for r in rows if r["direction"] == "upstream"}
    assert {"HTL-Z1001-FCU", "HTL-MAU-CORR", "HTL-RISER-E", "HTL-ETS", "DCP-WB"} <= upstream
    room = next(r for r in rows if r["id"] == "HTL-R1001")
    assert room["direction"] == "downstream" and room["stays"] == []  # the room was unsold that night


def test_a_guest_room_shows_its_stay_and_everything_that_cools_it(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    rows = affected(guard, dbs["hotel"], "HTL-R1108", "2026-09-01", "2026-09-07")
    _tree(rows)
    assert rows[0]["stays"] == ["RS-HTL-R1108-2026-08-31"]
    assert [r["direction"] for r in rows[1:]] == ["upstream"] * (len(rows) - 1)
    assert (
        next(r for r in rows if r["id"] == "HTL-ETS")["via"] == "HTL-MAU-CORR"
    )  # the lower id of two at depth 3


def test_classes_count_only_on_the_window_s_weekdays_in_term(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    def classes(since: str, until: str) -> list[str]:
        return affected(guard, dbs["campus"], "LH-R101", since, until, limit=1)[0]["classes"]

    assert classes("2025-03-02", "2025-03-02")  # a Sunday in the spring term
    assert classes("2025-03-07", "2025-03-07") == []  # a Friday
    assert classes("2025-08-10", "2025-08-16") == []  # between terms


def test_the_plant_reaches_every_building_and_the_limit_keeps_the_nearest(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    rows = affected(guard, dbs["campus"], "DCP-1", "2025-02-09", "2025-02-15")
    _tree(rows)
    assert {r["id"] for r in rows if r["label"] == "Building"} == {
        "QA-DOH-ADM",
        "QA-DOH-ENG",
        "QA-DOH-LH",
        "QA-DOH-LIB",
    }
    assert [r["id"] for r in rows if r["direction"] == "upstream"] == ["DCP-1-TES"]
    assert any(r["classes"] for r in rows)
    first = affected(guard, dbs["campus"], "DCP-1", "2025-02-09", "2025-02-15", limit=10)
    assert first == rows[:10]
    assert first[0]["reached"] == len(rows)


def test_it_walks_only_the_supply_relationships(dbs: dict[str, relate.Connection]) -> None:
    statement = Catalog.load(REPO / "queries").get("agent_affected").statement
    for walk in ("((a)-[:", "((a)<-[:"):
        types = statement.split(walk, 1)[1].split("]", 1)[0]
        assert set(types.split("|")) == DOWNSTREAM
    assert "(origin) ((a)" in statement  # each walk starts from the bound node
