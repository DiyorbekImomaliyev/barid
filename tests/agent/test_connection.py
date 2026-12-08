"""agent_connection: two things joined through the building, findings on request, never through a riser."""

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
STORES = {"campus": REPO / "stores" / "qa-doh-campus.rl", "hotel": REPO / "stores" / "qa-doh-hotel.rl"}
FINDING_LINKS = {"ON", "SYMPTOM_IN", "RAISED_FOR", "COVERS"}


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


def paths(
    guard: Guard, db: relate.Connection, a: str, b: str, *, through: str | None = None, groups: int = 2
) -> list[dict[str, Any]]:
    """Run it as the agent would: through the guard, then the catalogue query."""
    params = {"from": a, "to": b, "through": through, "groups": groups, "limit": 100}
    decision = guard.decide(READ_CYPHER, {"statement": "agent_connection", "parameters": params})
    assert decision.allow, decision.reason
    return [dict(r) for r in run(db, guard.queries["agent_connection"], decision.params)]


def ids(path: dict[str, Any]) -> list[str]:
    return [n["id"] for n in path["nodes"]]


def types(path: dict[str, Any]) -> set[str]:
    return {r["type"] for r in path["relationships"]}


def test_the_board_room_reaches_the_plant_through_the_building_not_a_fault(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    found = paths(guard, dbs["campus"], "ADM-R102", "DCP-1")
    assert found and all(not types(p) & FINDING_LINKS for p in found)
    shortest = [p for p in found if p["group"] == 1]
    # Its own supply chain is among the shortest: room, zone, air box, air unit, station, plant.
    assert ["ADM-R102", "ADM-L1-Z2", "ADM-L1-Z2-VAV", "ADM-AHU-1", "ETS-ADM", "DCP-1"] in [
        ids(p) for p in shortest
    ]
    # Asked to, it walks the findings too: a fault seen in the zone and on the station is the shorter link.
    with_findings = paths(guard, dbs["campus"], "ADM-R102", "DCP-1", through="findings", groups=1)
    assert with_findings and all(types(p) & FINDING_LINKS for p in with_findings)
    assert with_findings[0]["hops"] < shortest[0]["hops"]


def test_a_unit_is_one_hop_from_the_timetable_it_follows(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    found = paths(guard, dbs["campus"], "ADM-AHU-1", "QA-DOH-ADM:SCHEDULE:office", groups=1)
    assert [(p["hops"], [r["type"] for r in p["relationships"]]) for p in found] == [
        (1, ["FOLLOWS_SCHEDULE"])
    ]
    # A timetable is not the way between two units that follow it: the Library's air units share one.
    to_plant = paths(guard, dbs["campus"], "LIB-AHU-1", "DCP-1")
    assert to_plant and all(n["label"] != "OperatingSchedule" for p in to_plant for n in p["nodes"])
    assert [ids(p) for p in to_plant if p["group"] == 1] == [["LIB-AHU-1", "ETS-LIB", "DCP-1"]]


def _through_a_riser(path: dict[str, Any]) -> bool:
    """A riser in the middle of the path: climbed to from one fan coil and left to another."""
    return any(n["label"] == "Collection" for n in path["nodes"][1:-1])


def test_a_riser_is_never_the_way_between_two_of_its_fan_coils(
    guard: Guard, dbs: dict[str, relate.Connection]
) -> None:
    hotel = dbs["hotel"]
    to_plant = paths(guard, hotel, "HTL-Z1203-FCU", "DCP-WB")
    assert to_plant and not any(_through_a_riser(p) for p in to_plant)
    assert ids(to_plant[0]) == ["HTL-Z1203-FCU", "HTL-ETS", "DCP-WB"]
    siblings = paths(guard, hotel, "HTL-Z1203-FCU", "HTL-Z1204-FCU")
    assert siblings and not any(_through_a_riser(p) for p in siblings)
    # A riser at an end is walked down to its parts.
    from_riser = paths(guard, hotel, "HTL-RISER-E", "DCP-WB", groups=1)
    assert from_riser and all(
        p["relationships"][0] == {"type": "HAS_PART", "direction": "->"} for p in from_riser
    )
