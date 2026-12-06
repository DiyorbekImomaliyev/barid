"""``barid onboard``: a Brick model or a hotel's PMS feed loaded in one command, through Relate extensions.

The Brick sample is a fictional teaching annex written for the repository; the hotel samples are
invented PMS feeds that continue the simulated hotel. The host (``relate run``) owns the store and
commits each import as one transaction under the store's graph type, so a model the graph type
refuses leaves the store as it was.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import relate
from typer.testing import CliRunner

from barid.cli import app
from barid.store import open_store
from barid.stores import onboard
from barid.stores.onboard import (
    BRICK_SAMPLE,
    HOTEL_EVENTS,
    HOTEL_ROOMS,
    OnboardError,
    onboard_brick,
    onboard_hotel,
)

REPO = Path(__file__).resolve().parents[2]
HOTEL = REPO / "stores" / "qa-doh-hotel.rl"

ANNEX = {
    "Point": 24, "Room": 8, "Equipment": 6, "Zone": 5, "VAV": 4, "AHU": 2, "Floor": 2, "Meter": 2,
    "Building": 1, "Chiller": 1, "FCU": 1, "Site": 1,
}  # fmt: skip
"""What the sample annex holds, by label."""
UNBOUND = {
    "ahu_cooling_valve_not_closing",
    "ahu_cooling_valve_not_tracking",
    "ahu_oa_damper_feedback_mismatch",
}
"""The AHU rules the annex cannot run: it has commands but no valve or damper position feedback."""
FAKE_VALUES = ("Test Guest", "example.invalid", "CNF-", "X000", "+000 0000", "Test Event", "Test Contact")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- the samples


def test_the_brick_sample_is_fictional_licensed_and_maps_completely() -> None:
    from barid.twin.brick import map_model, parse  # noqa: PLC0415 - rdflib-heavy

    text = BRICK_SAMPLE.read_text(encoding="utf-8")
    header = "\n".join(line for line in text.splitlines() if line.startswith("#"))
    assert "Apache-2.0" in header and "fictional" in header.lower()
    model = map_model(parse(text), "teaching-annex")
    assert not model.unknown_classes and not model.unmapped_predicates
    labels = {key.removeprefix("label:"): n for key, n in model.counts.items() if key.startswith("label:")}
    assert labels == ANNEX and model.counts["entities"] == sum(ANNEX.values())
    assert model.counts["points_with_stream"] == ANNEX["Point"]  # every point names its trend


def test_both_extensions_pass_the_hosts_check() -> None:
    if shutil.which("relate") is None:
        pytest.skip("relate CLI not installed")
    for name in ("brick-import", "hotel-import"):
        checked = subprocess.run(
            ["relate", "--no-agent-mode", "extension", "check", str(onboard.EXTENSIONS / name)],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert checked.returncode == 0, checked.stdout + checked.stderr


# --------------------------------------------------------------------------- brick


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_onboarding_the_sample_annex_loads_it_whole_and_passes_every_check(tmp_path: Path) -> None:
    store = tmp_path / "annex"
    first = onboard_brick(BRICK_SAMPLE, store=store)
    assert first.loaded == ANNEX and not first.before
    assert "57 nodes under 12 labels (57 new), 60 relationships (60 new)" in first.report
    assert "primary_label" in first.report  # the queries to try, as the host prints them
    assert first.checks and not any(first.checks.values())
    assert {rule for rule, ahus in first.rules.items() if not ahus} == UNBOUND == set(first.unbound)
    assert all(
        ahus == ["teaching-annex:ahu-1", "teaching-annex:ahu-2"] for ahus in first.rules.values() if ahus
    )

    again = onboard_brick(BRICK_SAMPLE, store=store)
    assert again.loaded == again.before == ANNEX
    assert "(0 new)" in again.report


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_the_graph_type_refuses_a_bad_model_and_the_store_is_unchanged(tmp_path: Path) -> None:
    from barid.twin.brick import map_model, parse, to_interchange  # noqa: PLC0415

    text = BRICK_SAMPLE.read_text(encoding="utf-8")
    document = to_interchange(map_model(parse(text), "annex"), source=BRICK_SAMPLE.name, text=text)
    zone = next(node for node in document["nodes"] if node["label"] == "Zone")
    zone["props"]["setpoint_c"] = "warm"  # the graph type declares setpoint_c :: FLOAT
    model = tmp_path / "annex.json"
    model.write_text(json.dumps(document), encoding="utf-8")
    store = tmp_path / "annex"
    with pytest.raises(OnboardError, match="nothing written"):
        onboard_brick(model, store=store)
    db = open_store(store, read_only=True)
    try:
        assert db.execute("MATCH (n) RETURN count(n) AS n").fetchall()[0]["n"] == 0
    finally:
        db.close()


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_the_command_prints_what_it_loaded_the_checks_and_the_queries(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["onboard", "brick", "--store", str(tmp_path / "annex")])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "In the store now: Point 24, Room 8" in out
    assert re.search(r"Store checks: (\d+) of \1 pass", out)
    assert "AHU fault rules that can run here: 9 of 12" in out
    assert len(re.findall(r"^  MATCH ", out, flags=re.MULTILINE)) == 3  # the extension's queries to try


def test_a_missing_model_or_a_committed_store_is_refused_before_anything_runs(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["onboard", "brick", str(tmp_path / "none.ttl")])
    assert result.exit_code == 1 and "is not a file" in result.output
    assert not (tmp_path / "none").exists()
    committed = REPO / "stores" / "qa-doh-campus.rl"
    with pytest.raises(OnboardError, match="never written"):
        onboard_brick(BRICK_SAMPLE, store=committed)
    with pytest.raises(OnboardError, match="never written"):
        onboard_hotel(HOTEL_ROOMS, store=HOTEL)


# --------------------------------------------------------------------------- hotel


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_onboarding_the_hotel_feed_writes_a_copy_never_the_committed_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not HOTEL.exists():
        pytest.skip("the hotel store is not built")
    committed = _digest(HOTEL)
    monkeypatch.setattr(onboard, "WORK", tmp_path / "work")
    first = onboard_hotel(HOTEL_ROOMS, events=HOTEL_EVENTS)
    assert first.store == tmp_path / "work" / "qa-doh-hotel.rl"
    assert first.loaded["RoomStay"] - first.before["RoomStay"] == 6
    assert first.loaded["Event"] - first.before["Event"] == 2
    assert "fields dropped by the allow-list" in first.report and "\n  MATCH" in first.report
    assert not [value for value in FAKE_VALUES if value in first.report]
    assert first.checks and not any(first.checks.values())

    again = onboard_hotel(HOTEL_ROOMS, events=HOTEL_EVENTS)
    assert again.loaded == again.before == first.loaded
    assert "stays: 0 new, 0 updated, 0 removed, 6 unchanged" in again.report
    assert _digest(HOTEL) == committed


# --------------------------------------------------------------------------- the stores and the extensions

_STAYS = (
    "MATCH (s:RoomStay)-[:IN_ROOM]->(r:GuestRoom) RETURN r.id AS room, toString(s.arrive) AS arrive, "
    "toString(s.depart) AS depart, s.guests AS guests"
)
_KNOWN = (
    "MATCH (r:GuestRoom) RETURN r.id AS id, toString(r.stays_from) AS first, toString(r.stays_until) AS last"
)


def _pms_feed(store: Path, feed: Path) -> int:
    """The store's stays as a PMS writes them: one row per guest room and known night, no guest field."""
    db = relate.connect(str(store), read_only=True)
    try:
        stays = [dict(r) for r in db.execute(_STAYS).fetchall()]
        known = [dict(r) for r in db.execute(_KNOWN).fetchall()]
    finally:
        db.close()
    staying: dict[tuple[str, str], list[object]] = {}
    for s in stays:
        night = dt.date.fromisoformat(s["arrive"])
        while night < dt.date.fromisoformat(s["depart"]):
            staying[s["room"], night.isoformat()] = ["rented", s["arrive"], s["depart"], s["guests"]]
            night += dt.timedelta(days=1)
    with feed.open("w", newline="", encoding="utf-8") as out:
        rows = csv.writer(out)
        rows.writerow(["room_id", "business_date", "status", "arrival_date", "departure_date", "adults"])
        for room in known:
            night, last = dt.date.fromisoformat(room["first"]), dt.date.fromisoformat(room["last"])
            while night <= last:
                day = night.isoformat()
                rows.writerow([room["id"], day, *staying.get((room["id"], day), ["vacant", "", "", ""])])
                night += dt.timedelta(days=1)
    return len(stays)


def _content(store: Path) -> list[str]:
    """Every node (labels, properties) and relationship (type, ends, properties), sorted."""
    db = relate.connect(str(store), read_only=True)
    try:
        nodes = db.execute("MATCH (n) RETURN labels(n) AS l, properties(n) AS p").fetchall()
        rels = db.execute("MATCH (a)-[e]->(b) RETURN type(e) AS t, a.id AS a, b.id AS b, properties(e) AS p")
        lines = [json.dumps(["N", sorted(r["l"]), r["p"]], sort_keys=True, default=str) for r in nodes]
        lines += [
            json.dumps(["R", r["t"], r["a"], r["b"], r["p"]], sort_keys=True, default=str) for r in rels
        ]
    finally:
        db.close()
    return sorted(lines)


@pytest.mark.cli
@pytest.mark.skipif(shutil.which("relate") is None, reason="relate CLI not installed")
def test_the_hotels_stays_through_hotel_import_are_the_store_the_builder_wrote(tmp_path: Path) -> None:
    """The builder writes the simulated stays itself; written through the extension, the store is the same.

    The committed hotel's stays become a PMS feed; on a copy, every stay and every room's known
    nights are removed and the feed is loaded with ``relate run hotel-import``. The copy's whole
    content, node for node and relationship for relationship, is then the committed store's.
    """
    if not HOTEL.exists():
        pytest.skip("the hotel store is not built")
    feed = tmp_path / "rooms.csv"
    stays = _pms_feed(HOTEL, feed)
    copy = tmp_path / "hotel.rl"
    shutil.copyfile(HOTEL, copy)
    db = relate.connect(str(copy))
    try:
        db.execute("MATCH (s:RoomStay) DETACH DELETE s").consume()
        db.execute("MATCH (r:GuestRoom) REMOVE r.stays_from, r.stays_until").consume()
    finally:
        db.close()
    report = onboard.run_extension("hotel-import", [str(feed)], copy)
    assert f"stays: {stays} new, 0 updated, 0 removed, 0 unchanged; 300 rooms' known nights widened" in report
    assert _content(copy) == _content(HOTEL)
