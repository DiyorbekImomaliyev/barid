"""The committed browser bundles hold no guest's personal data: the hotel's on its own, and the portfolio's.

A bundle is exported from a store that passes ``check_no_personal_data``; these tests check the files a
visitor downloads, apply the same rule to them, and look for what the hotel importer's tests forbid
(the personal values its sample PMS feed invents, and contact details in any form):

* the store's own check, run on a skeleton of the bundle's graph (every node and relationship with
  its labels and property names), and on every map in every other data file of the bundle;
* every stay is a room, two days and a count, named by its room and arrival day (Barid's own id,
  never a booking's);
* no file holds an invented personal value of the importer's samples, an email address or a phone
  number, and the audit pack's graph passes the check too.
"""

from __future__ import annotations

import json
import re
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import relate

from barid.catalog import Catalog

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "web" / "public" / "data"
BUNDLES = ("qa-doh-hotel", "qa-doh-portfolio")
CHECK = Catalog.load(REPO / "queries").get("check_no_personal_data").statement

FAKE_VALUES = (
    *("Test Guest", "example.invalid", "CNF-", "X000", "+000 0000", "1900-01-01", "Example Co", "RACK"),
    *("test note", "Test Event", "Test Contact", "DEP-"),
)
"""The personal values the hotel importer's sample feeds invent (tests/extensions/test_hotel_import.py)."""

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+\d{1,3}[ -]?\d{3,4}[ -]?\d{3,4}\b")
STAY_ID = re.compile(r"RS-[A-Z0-9-]+-\d{4}-\d{2}-\d{2}")
DESCRIPTIONS = {"catalog.json", "commands.json", "manifest.json"}
"""What the bundle is, not its data: query text, and the labels and property names it counts."""
ANSWERS = {"first-view.json"}
"""Catalogue runs answered on the bundle's graph, which the skeleton checks: their keys are the queries'
columns (``agent_affected`` counts a room's ``bookings``), not stored properties. Their values are checked
below like every file's."""


def _files(bundle: str) -> list[Path]:
    folder = DATA / bundle
    if not folder.is_dir():
        pytest.skip(f"{bundle} is not exported: run `make web-data`")
    return sorted(p for p in folder.iterdir() if p.is_file())


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def _maps(value: Any, where: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """Every map inside a JSON value, with where it is."""
    if isinstance(value, dict):
        yield where, value  # pyright: ignore[reportReturnType]
        for key, item in value.items():  # pyright: ignore[reportUnknownVariableType]
            yield from _maps(item, f"{where}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            yield from _maps(item, f"{where}[{i}]")


def _skeleton(tmp: Path, bundle: str) -> list[dict[str, Any]]:
    """The store's check, run on the bundle's labels and property names and on its data files' keys."""
    files = {p.name: p for p in _files(bundle)}
    db = relate.connect(str(tmp / "skeleton"))
    try:
        nodes = [
            {
                "labels": n["labels"],
                "props": dict.fromkeys(n["props"], True) | {"id": n["id"], "primary_label": n["labels"][0]},
            }
            for n in _jsonl(files["nodes.jsonl"])
        ]
        db.execute(
            "UNWIND $rows AS row CREATE (n:$(row.labels)) SET n = row.props", {"rows": nodes}
        ).consume()
        rels = [
            {"type": r["type"], "props": dict.fromkeys(r["props"], True)} for r in _jsonl(files["rels.jsonl"])
        ]
        db.execute(
            "UNWIND $rows AS row CREATE (:Skeleton)-[r:$(row.type)]->(:Skeleton) SET r = row.props",
            {"rows": rels},
        ).consume()
        maps = [
            {"props": {str(key): True for key in found} | {"id": f"{name}{where}"}}
            for name, path in files.items()
            if path.suffix == ".json" and name not in DESCRIPTIONS | ANSWERS
            for where, found in _maps(json.loads(path.read_text("utf-8")), "")
        ]
        db.execute("UNWIND $rows AS row CREATE (n:JsonMap) SET n = row.props", {"rows": maps}).consume()
        return [dict(row) for row in db.execute(CHECK).fetchall()]
    finally:
        db.close()


@pytest.mark.parametrize("bundle", BUNDLES)
def test_no_property_or_key_is_named_like_personal_data(tmp_path: Path, bundle: str) -> None:
    assert _skeleton(tmp_path, bundle) == []


@pytest.mark.parametrize("bundle", BUNDLES)
def test_no_file_holds_a_personal_value_an_email_or_a_phone_number(bundle: str) -> None:
    for path in _files(bundle):
        if path.suffix == ".tar":
            continue
        text = path.read_text("utf-8")
        assert not [v for v in FAKE_VALUES if v in text], path.name
        assert not EMAIL.findall(text), path.name
        assert not PHONE.findall(text), path.name


def test_a_stay_is_a_room_two_days_and_a_count() -> None:
    stays = [n for n in _jsonl(DATA / "qa-doh-hotel" / "nodes.jsonl") if "RoomStay" in n["labels"]]
    assert stays, "the hotel bundle carries the last days of stays"
    for stay in stays:
        assert set(stay["props"]) <= {"id", "primary_label", "status", "arrive", "depart", "guests"}, stay[
            "id"
        ]
        assert STAY_ID.fullmatch(stay["id"]), stay["id"]


def test_the_portfolio_holds_no_stay_room_or_guest_at_all() -> None:
    labels = {label for n in _jsonl(DATA / "qa-doh-portfolio" / "nodes.jsonl") for label in n["labels"]}
    assert not labels & {"RoomStay", "GuestRoom", "Room", "Zone", "Floor", "Point", "Meter"}


@pytest.mark.cli
def test_the_hotel_audit_pack_passes_the_check(tmp_path: Path) -> None:
    packs = [p for p in _files("qa-doh-hotel") if p.suffix == ".tar"]
    assert packs
    with tarfile.open(packs[0]) as tar:
        tar.extractall(tmp_path, filter="data")
    graph = next(tmp_path.glob("*/graph"))
    db = relate.connect(str(graph), read_only=True)
    try:
        assert [dict(row) for row in db.execute(CHECK).fetchall()] == []
    finally:
        db.close()
