"""The what-if preview: the twin with and without a card's fix, honest about being a simulation.

What must hold:

* a window run holds the store run's states (the preview simulates only the window and a
  warm-up, so this is what makes its figures the store's twin's figures);
* a preview is deterministic, cached by the digest of its inputs, and labelled a twin preview;
* the comfort guard refuses a fix that leaves occupied rooms out of band, naming them;
* a fix the twin already holds, or one with nothing to change, says so instead of a figure;
* for the twin's own interventions the preview sits beside what M&V measured, and the committed
  report states that gap;
* the store keeps each preview as a ``TwinPreview`` that ``PREVIEWS`` its card, never an
  Outcome, and the catalogue query finds the preview behind a card, work order or decision;
* the agent asks through its ``Previewer`` seam, never importing the twin.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import relate
from rich.console import Console
from typer.testing import CliRunner

from barid.agent.guard import WHATIF_PREVIEW, Guard
from barid.agent.tools import Toolbox
from barid.catalog import Catalog
from barid.cli import app
from barid.export.whatif import previews_json
from barid.live.whatif import (
    LABEL,
    PreviewRun,
    StorePreviewer,
    describe,
    load_twin,
    node_properties,
    plan_targets,
    summary,
    write_previews,
)
from barid.live.whatif_twin import WARMUP_DAYS, CampusTwin, HotelTwin
from barid.schema import stamp_labels
from barid.store import open_store, run
from barid.twin.hotel.simulate import hotel_drivers
from barid.twin.hotel.simulate import run as hotel_run
from barid.twin.simulate import controls, run_controls

REPO = Path(__file__).resolve().parents[2]
STORES = REPO / "stores"
CAMPUS, HOTEL = STORES / "qa-doh-campus.rl", STORES / "qa-doh-hotel.rl"
REPORT = REPO / "reports" / "whatif" / "whatif.json"

WEEKEND_CARD = "C-ahu_cooling_on_weekend:ADM-AHU-1:20261003T0700"
TOO_COLD_CARD = "C-zone_too_cold:ENG-L1-Z2:20260906T1600"
STANDBY_HELD_CARD = "C-zone_overcooled_unscheduled:LH-L1-Z3:20240623T1200"
RENTED_FLOORS_CARD = "C-guest_room_rented_setback:HTL-Z2301:20260809T0900"
RENTED_ROOM_CARD = "C-guest_room_rented_setback:HTL-Z1005:20260928T1530"

needs_stores = pytest.mark.skipif(
    not (CAMPUS.exists() and HOTEL.exists()), reason="the committed stores are not built"
)
pytestmark = needs_stores


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load(REPO / "queries")


@pytest.fixture(scope="module")
def campus_db() -> relate.Connection:
    return open_store(CAMPUS, read_only=True)


@pytest.fixture(scope="module")
def hotel_db() -> relate.Connection:
    return open_store(HOTEL, read_only=True)


@pytest.fixture(scope="module")
def campus() -> StorePreviewer:
    return StorePreviewer("campus", CAMPUS, root=REPO)


@pytest.fixture(scope="module")
def hotel() -> StorePreviewer:
    return StorePreviewer("hotel", HOTEL, root=REPO)


def _shown_order(db: relate.Connection, catalog: Catalog, card: str) -> str:
    """The work order the inbox shows on ``card`` (it follows the judgment that explains it)."""
    rows = run(db, catalog.get("agent_inbox"), {"building": None, "limit": 1000})
    return str(next(r["work_order_shown"] for r in rows if r["id"] == card))


def _one(previewer: StorePreviewer, db: relate.Connection, catalog: Catalog, target: str) -> PreviewRun:
    (plan,) = plan_targets(db, catalog, previewer.site, target)
    return previewer.run(db, catalog, plan)


# --------------------------------------------------------------------------- the window


def test_a_campus_window_run_holds_the_store_runs_states() -> None:
    twin = load_twin("campus", REPO)
    assert isinstance(twin, CampusTwin)
    campus, layout = twin.campus, twin.layout
    everything = frozenset(s.id for s in campus.scenarios) | {i.id for i in campus.interventions}
    weather = twin.book.weather
    whole = run_controls(
        campus, layout, twin.occ, weather, controls(campus, layout, twin.occ, everything), sizing=twin.sizing
    )
    first, last = dt.date(2025, 11, 1), dt.date(2026, 10, 31)
    warm = first - dt.timedelta(days=WARMUP_DAYS)
    occ = twin.window_occupancy(warm, last)
    hours = slice((warm - campus.start).days * 24, ((last - campus.start).days + 1) * 24)
    cut = dataclasses.replace(
        weather,
        **{f.name: getattr(weather, f.name)[hours] for f in dataclasses.fields(weather)},
    )
    part = run_controls(
        campus, layout, occ, cut, controls(campus, layout, occ, everything), sizing=twin.sizing
    )
    skip = WARMUP_DAYS * 24
    temps = np.abs(part.zone_temp[skip:] - whole.zone_temp[hours][skip:])
    assert temps.max() < 0.01
    chw_part, chw_whole = part.building_chw_w[skip:].sum(), whole.building_chw_w[hours][skip:].sum()
    assert abs(chw_part - chw_whole) / chw_whole < 1e-4


def test_a_hotel_window_run_holds_the_store_runs_states() -> None:
    twin = load_twin("hotel", REPO)
    assert isinstance(twin, HotelTwin)
    hotel, layout, weather = twin.hotel, twin.layout, twin.book.weather
    drivers = hotel_drivers(
        hotel,
        layout,
        weather.index,
        occupants=twin.occupants,
        bookings=twin.bookings,
        active=list(hotel.scenarios),
        fixes=list(hotel.interventions),  # as the store's run: each work order from its date
    )
    whole = hotel_run(hotel, layout, weather, twin.controls, drivers, sizing=twin.sizing)
    first, last = dt.date(2025, 11, 1), dt.date(2026, 10, 31)
    warm = first - dt.timedelta(days=WARMUP_DAYS)
    hours = slice((warm - hotel.start).days * 24, ((last - hotel.start).days + 1) * 24)

    def cut(record: Any) -> Any:
        return dataclasses.replace(
            record,
            **{
                f.name: getattr(record, f.name)[hours]
                for f in dataclasses.fields(record)
                if isinstance(getattr(record, f.name), np.ndarray | type(weather.index))
            },
        )

    part = hotel_run(hotel, layout, cut(weather), cut(twin.controls), cut(drivers), sizing=twin.sizing)
    skip = WARMUP_DAYS * 24
    assert np.abs(part.balance.zone_temp[skip:] - whole.balance.zone_temp[hours][skip:]).max() < 0.01
    assert np.abs(part.balance.guest_rh[skip:] - whole.balance.guest_rh[hours][skip:]).max() < 0.1
    chw_part, chw_whole = (
        part.meters.building_chw_w[skip:].sum(),
        whole.meters.building_chw_w[hours][skip:].sum(),
    )
    assert abs(chw_part - chw_whole) / chw_whole < 1e-4


def test_recomputing_rooms_under_the_same_faults_changes_nothing() -> None:
    twin = load_twin("hotel", REPO)
    assert isinstance(twin, HotelTwin)
    hours = slice(24 * 400, 24 * 430)
    rooms = list(range(0, twin.layout.n_guest, 37))
    spliced = twin._guest(rooms, list(twin.hotel.scenarios), hours)  # pyright: ignore[reportPrivateUsage]
    for f in dataclasses.fields(spliced):
        assert np.array_equal(getattr(spliced, f.name), getattr(twin.controls, f.name)[hours]), f.name


def test_the_weather_a_preview_uses_is_weather_its_date_has_seen() -> None:
    twin = load_twin("campus", REPO)
    assert isinstance(twin, CampusTwin)
    days = [dt.date(2025, 1, 1) + dt.timedelta(days=i) for i in range(365)]
    as_of = dt.date(2025, 1, 11)
    central, _ = twin.book.variant("central", days, as_of)
    mild, picked = twin.book.variant("mild", days, as_of)
    book = twin.book.weather
    start = twin.campus.start
    # A day after the preview's date takes the same day a year earlier; one before keeps its own.
    for day in (dt.date(2025, 1, 5), dt.date(2025, 6, 1)):
        source = day if day <= as_of else day.replace(year=2024)
        row = (source - start).days * 24 + 12
        assert central.t_out[(day - days[0]).days * 24 + 12] == book.t_out[row]
    assert set(picked.values()) == {2024}
    assert np.array_equal(central.index, mild.index)


# --------------------------------------------------------------------------- the preview


def test_a_preview_is_deterministic_labelled_and_cached(
    campus: StorePreviewer, campus_db: relate.Connection, catalog: Catalog, tmp_path: Path
) -> None:
    fresh = StorePreviewer("campus", CAMPUS, root=REPO, cache_dir=tmp_path)
    first = _one(fresh, campus_db, catalog, TOO_COLD_CARD)
    again = _one(
        StorePreviewer("campus", CAMPUS, root=REPO, cache_dir=tmp_path), campus_db, catalog, TOO_COLD_CARD
    )
    other = _one(campus, campus_db, catalog, TOO_COLD_CARD)
    assert not first.cached and again.cached
    assert first.preview == again.preview == other.preview
    preview = first.preview
    assert preview["kind"] == LABEL == "twin preview" and preview["simulated"] is True
    assert preview["digest"].startswith("sha256:") and (tmp_path / f"{preview['digest'][7:]}.json").exists()
    assert "saving" not in json.dumps({k: v for k, v in preview.items() if k != "measured"}).lower()


def test_a_fix_for_an_open_problem_is_previewed_over_the_last_year(
    campus: StorePreviewer, campus_db: relate.Connection, catalog: Catalog
) -> None:
    preview = _one(campus, campus_db, catalog, TOO_COLD_CARD).preview
    assert preview["window"] == {"start": "2025-11-01", "end": "2026-10-31", "days": 365}
    assert preview["problem"] == "carries on through the window"
    assert preview["verdict"] == "pass"
    assert preview["kwh_low"] <= preview["kwh"] <= preview["kwh_high"] and preview["kwh"] > 0
    comfort = preview["comfort"]
    assert comfort["hours_out_after"] < comfort["hours_out_before"]


def test_the_comfort_guard_refuses_a_fix_that_leaves_occupied_rooms_out_of_band(
    campus: StorePreviewer, campus_db: relate.Connection, catalog: Catalog
) -> None:
    preview = _one(campus, campus_db, catalog, WEEKEND_CARD).preview
    assert preview["verdict"] == "refused" and preview["kwh"] > 0
    refused = {r["zone"]: r for r in preview["refused_rooms"]}
    lobby = refused["ADM-L0-Z1"]
    assert lobby["rooms"] == ["Reception and lobby"]
    assert lobby["out_after"] - lobby["out_before"] > 0.01 * lobby["occupied_hours"]
    assert lobby["out_after"] > 0.03 * lobby["occupied_hours"]
    assert "Reception and lobby" in preview["reason"] and lobby["when"][0].startswith("Sun ")


def test_a_fix_already_in_force_changes_nothing_and_says_why(
    campus: StorePreviewer, campus_db: relate.Connection, catalog: Catalog
) -> None:
    run_ = _one(campus, campus_db, catalog, STANDBY_HELD_CARD)
    preview = run_.preview
    assert preview["verdict"] == "no_change" and "kwh" not in preview
    assert "I1 from 2025-01-12" in preview["reason"]
    assert "I1 from 2025-01-12" in node_properties(preview, dt.date(2026, 10, 31))["in_force"]


def test_a_hotel_fix_is_previewed_room_by_room(
    hotel: StorePreviewer, hotel_db: relate.Connection, catalog: Catalog
) -> None:
    floors = _one(hotel, hotel_db, catalog, RENTED_FLOORS_CARD).preview
    assert floors["verdict"] in {"pass", "refused"} and floors["kwh"] > 0
    assert floors["comfort"]["zones"] >= 72 and "humid_before" in floors["comfort"]
    single = _one(hotel, hotel_db, catalog, RENTED_ROOM_CARD).preview
    assert single["verdict"] == "no_change"


_CARD_ZONES = """
MATCH (c:InboxItem)
RETURN c.id AS card,
       COLLECT { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:ON|SYMPTOM_IN]->(z:Zone)
                 RETURN DISTINCT z.id LIMIT 2000 } AS zones
"""


def test_every_cards_preview_acts_on_every_zone_the_graph_gives_it(
    hotel_db: relate.Connection, catalog: Catalog
) -> None:
    """A grouped card's preview scope is every zone its findings are on or show in (its RAISED_FOR
    and COVERS edges), never a list cut short: the 72-room card previews 72 rooms, the ETS's all."""
    graph = {str(r["card"]): {str(z) for z in r["zones"]} for r in hotel_db.execute(_CARD_ZONES).fetchall()}
    assert max(len(z) for z in graph.values()) > 50
    plans = [p for p in plan_targets(hotel_db, catalog, "hotel") if p.target_label == "InboxItem"]
    assert plans
    for plan in plans:
        assert plan.fix is None or graph[plan.target] <= set(plan.fix.zones), plan.target


def test_the_terminal_says_twin_preview_never_saving(
    campus: StorePreviewer, campus_db: relate.Connection, catalog: Catalog
) -> None:
    run_ = _one(campus, campus_db, catalog, WEEKEND_CARD)
    console = Console(record=True, width=160)
    console.print(describe(run_.preview, source="computed now"))
    console.print(summary("campus", [(run_.preview, "computed now")]))
    text = console.export_text()
    assert text.count("Twin preview (simulated)") == 1 and "Twin previews (simulated): campus" in text
    assert "refused" in text and "Reception and lobby" in text
    assert "saving" not in text.lower()


def _work_orders(db: relate.Connection, catalog: Catalog) -> dict[str, list[str]]:
    """Each work order the inbox shows, with its cards (the ids follow the recorded judgments)."""
    orders: dict[str, list[str]] = {}
    for row in run(db, catalog.get("agent_inbox"), {"building": None, "limit": 1000}):
        if row.get("work_order"):
            orders.setdefault(str(row["work_order"]), []).append(str(row["id"]))
    return orders


def test_a_work_order_resolves_to_its_cards(campus_db: relate.Connection, catalog: Catalog) -> None:
    order = next(o for o, cards in sorted(_work_orders(campus_db, catalog).items()) if len(cards) == 2)
    plans = plan_targets(campus_db, catalog, "campus", order)
    assert len(plans) == 2 and {p.target_label for p in plans} == {"InboxItem"}
    with pytest.raises(LookupError):
        plan_targets(campus_db, catalog, "campus", "C-no-such-card")


# --------------------------------------------------------------------------- against measurement


@pytest.mark.parametrize(
    ("site", "intervention"),
    [
        ("campus", "I1"),
        pytest.param(
            "campus",
            "I2",
            marks=pytest.mark.xfail(
                strict=True,
                reason="the flagship's approved card carries I2 as its work order, and plan_targets "
                "prefers a card to a measured intervention; reordering it edits barid.live.whatif, whose "
                "source the preview key digests, so it waits for the next recording",
            ),
        ),
        ("hotel", "I3"),
    ],
)
def test_the_preview_of_an_intervention_sits_beside_what_mv_measured(
    site: str, intervention: str, request: pytest.FixtureRequest, catalog: Catalog
) -> None:
    previewer: StorePreviewer = request.getfixturevalue(site)
    db: relate.Connection = request.getfixturevalue(f"{site}_db")
    preview = _one(previewer, db, catalog, intervention).preview
    assert preview["kind"] == "twin preview" and preview["verdict"] == "pass" and preview["kwh"] > 0
    measured = preview["measured"]
    central = preview["by_weather"][0]["meter_kwh_th"]
    assert preview["as_of"] < preview["window"]["start"]
    assert abs(central - measured["saved_kwh"]) / measured["saved_kwh"] < 0.2
    stated = json.loads(REPORT.read_text(encoding="utf-8"))["interventions"][intervention]
    assert stated["preview_kwh_th"] == central
    assert stated["measured_kwh_th"] == measured["saved_kwh"]


def test_the_hotel_work_order_is_the_twins_own_counterfactual(
    hotel: StorePreviewer, hotel_db: relate.Connection, catalog: Catalog
) -> None:
    """I3 covers the pool overnight: the preview acts on the pool hall unit's meter alone, and on
    the window's own weather it is the saving the twin publishes as I3's truth."""
    (plan,) = plan_targets(hotel_db, catalog, "hotel", "I3")
    assert plan.fix is not None and plan.fix.meter == "HTL-AHU-POOL-M-CHW"
    hindsight = hotel.run(
        hotel_db,
        catalog,
        dataclasses.replace(plan, fix=dataclasses.replace(plan.fix, as_of=plan.fix.window[1])),
    )
    central = hindsight.preview["by_weather"][0]
    assert central["meter_kwh_th"] == pytest.approx(central["kwh_th"], rel=1e-3)
    assert central["meter_kwh_th"] == pytest.approx(41_097, rel=0.02)  # reports/mv/hotel_I3.md
    comfort = hindsight.preview["comfort"]  # the pool hall: the cover acts only while it is closed
    assert comfort["zones"] == 1 and comfort["hours_out_after"] <= comfort["hours_out_before"]


# --------------------------------------------------------------------------- what the store holds


def _cli(*args: str) -> Any:
    result = CliRunner().invoke(app, ["whatif", *args, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_the_command_prints_the_preview_stored_at_build_without_the_twin() -> None:
    (stored,) = _cli("I3", "--site", "hotel")
    assert stored["stored"] is True and stored["source"] == "stored at build, as of 2025-10-31"
    assert stored["kind"] == "twin preview" and stored["simulated"] is True
    assert stored["verdict"] == "pass" and stored["kwh"] > 0
    code = (
        "import sys\n"
        "from barid.live.whatif_view import read_stored\n"
        "from pathlib import Path\n"
        f"assert read_stored(Path({str(HOTEL)!r}), Path({str(REPO)!r}), 'I3')\n"
        "heavy = ('barid.twin', 'barid.mv', 'barid.live.whatif_twin')\n"
        "print(sorted(m for m in sys.modules if m.startswith(heavy)))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_the_command_finds_the_preview_behind_a_work_order_on_either_site(
    campus_db: relate.Connection, catalog: Catalog
) -> None:
    previews = _cli(_shown_order(campus_db, catalog, WEEKEND_CARD))
    assert [p["target"] for p in previews] == [WEEKEND_CARD]
    assert previews[0]["verdict"] == "refused" and previews[0]["source"].startswith("stored at build")


def test_recomputing_reproduces_the_preview_stored_at_build() -> None:
    (fresh,) = _cli(TOO_COLD_CARD, "--site", "campus", "--recompute")
    assert fresh["stored"] is False and fresh["cached"] is False
    assert fresh["matches_stored"] == {
        "stored_as_of": "2026-10-31",
        "digest_matches": True,
        "figures_match": True,
        "differs": [],
    }
    assert "inputs digest matches, figures match" in fresh["source"]


# --------------------------------------------------------------------------- the graph


def test_previews_are_stored_as_twin_previews_never_outcomes(
    campus: StorePreviewer, campus_db: relate.Connection, catalog: Catalog, tmp_path: Path
) -> None:
    copy = tmp_path / "campus.rl"
    shutil.copyfile(CAMPUS, copy)
    db = open_store(copy)
    try:
        before = db.execute("MATCH (o:Outcome) RETURN count(o) AS n").fetchall()[0]["n"]
        db.execute("MATCH (p:TwinPreview) DETACH DELETE p")
        plans = plan_targets(db, catalog, "campus", WEEKEND_CARD) + plan_targets(db, catalog, "campus", "I1")
        previews = [campus.run(db, catalog, p).preview for p in plans]
        assert write_previews(db, previews, dt.date(2026, 10, 31)) == 2
        assert db.execute("MATCH (o:Outcome) RETURN count(o) AS n").fetchall()[0]["n"] == before
        order = _shown_order(db, catalog, WEEKEND_CARD)
        rows = run(db, catalog.get("agent_whatif_preview"), {"id": order, "limit": 20})
        assert [(r["target"], r["verdict"], r["simulated"]) for r in rows] == [
            (WEEKEND_CARD, "refused", True)
        ]
        assert rows[0]["kwh"] == previews[0]["kwh"]
        rows = run(db, catalog.get("agent_whatif_preview"), {"id": "I1", "limit": 20})
        assert [r["as_of"] for r in rows] == [dt.date(2025, 1, 11)]
        db.execute(
            "MATCH (c:InboxItem {id: $card}) CREATE (d:Decision {id: 'D-test', kind: 'approve', "
            "role: 'manager', at: datetime('2026-11-02T09:00:00+03:00'), command_id: 'cmd-test'})"
            "-[:DECIDES]->(c)",
            {"card": WEEKEND_CARD},
        )
        rows = run(db, catalog.get("agent_whatif_preview"), {"id": "D-test", "limit": 20})
        assert [(r["decision"], r["target"]) for r in rows] == [("D-test", WEEKEND_CARD)]
        exported = json.loads(previews_json(db) or b"{}")
        entry = exported["previews"][WEEKEND_CARD]
        assert exported["kind"] == entry["kind"] == "twin preview" and entry["simulated"] is True
        assert entry["kwh"] == previews[0]["kwh"] and entry["verdict"] == "refused"
        stamp_labels(db)  # as the build does after its hooks
        for check in catalog.of_kind("checks"):
            assert not db.execute(check.statement).fetchall(), check.id
    finally:
        db.close()


# --------------------------------------------------------------------------- the agent's seam


class _Twin:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def preview(self, target: str, *, site: str | None = None) -> list[dict[str, Any]]:
        self.asked.append(target)
        if target == "nothing":
            raise LookupError("nothing: no card with that id")
        return [{"kind": "twin preview", "simulated": True, "target": target, "kwh": 1.0}]


def test_the_agent_asks_through_its_seam(campus_db: relate.Connection, catalog: Catalog) -> None:
    guard = Guard(catalog)
    assert guard.decide(WHATIF_PREVIEW, {"target": WEEKEND_CARD}).allow
    twin = _Twin()
    box = Toolbox(db=campus_db, guard=guard, whatif=twin)
    text, error = box.call(WHATIF_PREVIEW, {"target": WEEKEND_CARD})
    assert not error and json.loads(text)["previews"][0]["kind"] == "twin preview"
    assert json.loads(box.call(WHATIF_PREVIEW, {"target": "nothing"})[0]) == {
        "error": "nothing: no card with that id"
    }
    assert box.call(WHATIF_PREVIEW, {"target": "MATCH (n) DETACH DELETE n"})[1]
    assert twin.asked == [WEEKEND_CARD, "nothing"]


def test_the_agent_never_imports_the_twin() -> None:
    code = (
        "import sys, barid.agent.tools, barid.agent.guard\n"
        "print(sorted(m for m in sys.modules if m.startswith(('barid.twin', 'barid.live.whatif'))))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"
