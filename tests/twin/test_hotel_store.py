"""The hotel twin end to end: graph, streams, privacy, determinism and ground truth.

The fast tests run the hotel over August to October 2026 (the GRMS trend window, which holds
five of the eight planted faults) on the synthetic Doha weather of conftest.py, made as humid
as a Doha late summer. The data test rebuilds the committed calibration from the campus's ERA5
drivers.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterator, Sequence
from importlib import resources
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import relate
import yaml

from barid.catalog import Catalog
from barid.store import open_store, transaction
from barid.twin.era5 import Weather, weather_from_frame
from barid.twin.hotel.graph import build_hotel_graph, hotel_day_profile_rows, stay_rows
from barid.twin.hotel.outputs import (
    hotel_calibration,
    hotel_ground_truth,
    meter_watts,
    write_hotel_timeseries,
)
from barid.twin.hotel.reports import hotel_calibration_markdown, hotel_ground_truth_markdown
from barid.twin.hotel.scenario import DEFAULT_HOTEL_SCENARIO, HotelScenario, load_hotel_scenario
from barid.twin.hotel.series import HotelSeries, hotel_series, stream_noise
from barid.twin.hotel.simulate import HotelResult, simulate_hotel
from barid.twin.outputs import read_weather
from barid.twin.simulate import NOISE

REPO = Path(__file__).resolve().parents[2]
CAMPUS_WEATHER = REPO / "stores" / "timeseries" / "qa-doh-campus" / "weather.parquet"
START, END = dt.date(2026, 8, 1), dt.date(2026, 10, 31)
COVER_FROM = dt.date(2026, 9, 15)
# The synthetic weather's dew point peaks near 23 degC; a Doha August-September runs near 28.
HUMID_SUMMER_K = 6.0
STAY_KEYS = {"id", "primary_label", "status", "arrive", "depart", "guests"}
# Anything that would name, reach or describe a guest. RoomStay.guests (a head count) is the
# one allowed match.
PERSONAL = re.compile(
    r"^(guest|booking|reservation)|email|phone|passport|nationality|surname|first_?name|last_?name"
    r"|contact|birth|gender|folio|loyalty",
    re.IGNORECASE,
)


def _short_hotel() -> HotelScenario:
    text = resources.files("barid.twin").joinpath("scenarios", DEFAULT_HOTEL_SCENARIO).read_text("utf-8")
    raw: dict[str, Any] = yaml.safe_load(text)
    raw["period"] = {"start": START, "end": END}
    raw["design_period"] = {"start": START, "end": dt.date(2026, 8, 31)}
    raw["scenarios"] = [s for s in raw["scenarios"] if s["end"] >= START]
    # The pool cover, moved into the short period: half the time before it, half after.
    for fix in raw["interventions"]:
        fix["date"] = COVER_FROM
        fix["mv"] = {
            **fix["mv"],
            "baseline": [START, COVER_FROM - dt.timedelta(days=1)],
            "reporting": [COVER_FROM, END],
        }
    return HotelScenario.model_validate(raw)


@pytest.fixture(scope="module")
def hotel() -> HotelScenario:
    return _short_hotel()


@pytest.fixture(scope="module")
def hotel_weather(hotel: HotelScenario, weather: Weather) -> Weather:
    dates = weather.index.date
    keep = (dates >= hotel.start) & (dates <= hotel.end)
    t_out = weather.t_out[keep]
    return weather_from_frame(
        weather.index[keep],
        t_out,
        np.minimum(weather.t_dew[keep] + HUMID_SUMMER_K, t_out),
        weather.ghi[keep],
        weather.pressure_pa[keep],
    )


@pytest.fixture(scope="module")
def result(hotel: HotelScenario, hotel_weather: Weather) -> HotelResult:
    return simulate_hotel(hotel, hotel_weather)


@pytest.fixture(scope="module")
def series(result: HotelResult) -> HotelSeries:
    return hotel_series(result)


@pytest.fixture(scope="module")
def hotel_store(result: HotelResult, series: HotelSeries, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("hotel") / "store"
    db = open_store(path)
    with transaction(db):
        build_hotel_graph(db, result, series)
    db.close()
    return path


@pytest.fixture(scope="module")
def series_dir(result: HotelResult, series: HotelSeries, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("hotel-series")
    write_hotel_timeseries(series, out, result.hotel.weather_station.id)
    return out


@pytest.fixture
def db(hotel_store: Path) -> Iterator[relate.Connection]:
    conn = open_store(hotel_store, read_only=True)
    yield conn
    conn.close()


def _rows(db: relate.Connection, statement: str) -> Sequence[dict[str, Any]]:
    return db.execute(statement).fetchall()


def _one(db: relate.Connection, statement: str) -> object:
    return _rows(db, statement)[0]["v"]


# --------------------------------------------------------------------------- the graph


def test_every_check_passes(db: relate.Connection) -> None:
    for check in Catalog.load(REPO / "queries").of_kind("checks"):
        assert db.execute(check.statement).fetchall() == [], check.id


def test_the_hotel_is_marked_simulated(db: relate.Connection) -> None:
    site = _rows(db, "MATCH (s:Site) RETURN s.simulated AS sim, s.provenance AS p")[0]
    assert site["sim"] is True and "Not measured" in site["p"]
    assert _one(db, "MATCH (m:Meter) WHERE m.simulated <> true RETURN count(m) AS v") == 0


def test_every_guest_room_has_its_number_and_its_stays(db: relate.Connection, result: HotelResult) -> None:
    rooms = _rows(
        db,
        "MATCH (r:GuestRoom:Room) RETURN count(r) AS n, count(DISTINCT r.number) AS numbers, "
        "count(r.room_type) AS types, count(r.has_balcony) AS balconies",
    )[0]
    assert rooms == {"n": 300, "numbers": 300, "types": 300, "balconies": 300}
    stays = _one(db, "MATCH (s:RoomStay)-[:IN_ROOM]->(:GuestRoom) RETURN count(s) AS v")
    assert stays == len(stay_rows(result)) > 300
    # Each room states the nights its stays are known for, so a night with no stay reads as vacant.
    known = _rows(
        db,
        "MATCH (r:GuestRoom) "
        "RETURN DISTINCT toString(r.stays_from) AS first, toString(r.stays_until) AS last",
    )
    hotel = result.hotel
    assert known == [{"first": hotel.grms.trend_from.isoformat(), "last": hotel.end.isoformat()}]


def test_the_plant_reaches_every_zone(db: relate.Connection) -> None:
    reached = _one(
        db,
        "MATCH (:CoolingPlant)-[:SUPPLIES_ETS]->(:ETS)-[:CHW_SUPPLIES]->(u) "
        "MATCH (u) (()-[:FEEDS|SERVES]->()){1,2} (z:Zone) RETURN count(DISTINCT z) AS v",
    )
    assert reached == _one(db, "MATCH (z:Zone) RETURN count(z) AS v") == 334


def test_each_riser_holds_the_fan_coils_of_its_stacks(db: relate.Connection) -> None:
    risers = _rows(
        db,
        "MATCH (c:Collection)-[:HAS_PART]->(f:FCU) RETURN c.id AS riser, count(f) AS n ORDER BY riser",
    )
    assert risers == [{"riser": "HTL-RISER-E", "n": 150}, {"riser": "HTL-RISER-W", "n": 150}]


def test_branch_meters_name_their_branch_and_the_building_meter_meters_the_building(
    db: relate.Connection,
) -> None:
    branches = _rows(
        db, "MATCH (m:Meter)-[:METERS]->(:ETS) RETURN m.id AS meter, m.branch AS branch ORDER BY meter"
    )
    assert branches == [
        {"meter": "HTL-MAU-CORR-M-CHW", "branch": "HTL-MAU-CORR"},
        {"meter": "HTL-MAU-KITCHEN-M-CHW", "branch": "HTL-MAU-KITCHEN"},
        {"meter": "HTL-RISER-E-M-CHW", "branch": "HTL-RISER-E"},
        {"meter": "HTL-RISER-W-M-CHW", "branch": "HTL-RISER-W"},
    ]
    assumed = _rows(db, "MATCH (m:Meter) WHERE m.assumption IS NOT NULL RETURN m.id AS id ORDER BY id")
    assert assumed == [{"id": "HTL-RISER-E-M-CHW"}, {"id": "HTL-RISER-W-M-CHW"}]
    building = _rows(db, "MATCH (m:Meter)-[:METERS]->(:Building) RETURN m.kind AS kind ORDER BY kind")
    assert building == [{"kind": "chilledwater"}, {"kind": "electricity"}]


# --------------------------------------------------------------------------- privacy


def test_no_guest_identity_in_the_graph(db: relate.Connection) -> None:
    keys = _rows(db, "MATCH (n) UNWIND keys(n) AS k RETURN DISTINCT n.primary_label AS label, k AS key")
    leaks = [
        r for r in keys if PERSONAL.search(r["key"]) and (r["label"], r["key"]) != ("RoomStay", "guests")
    ]
    assert leaks == []
    stay_keys = _rows(db, "MATCH (s:RoomStay) UNWIND keys(s) AS k RETURN DISTINCT k AS key")
    assert {r["key"] for r in stay_keys} == STAY_KEYS
    rel_keys = _rows(db, "MATCH ()-[r]->() UNWIND keys(r) AS k RETURN DISTINCT k AS key")
    assert [r for r in rel_keys if PERSONAL.search(r["key"])] == []
    labels = {r["l"] for r in _rows(db, "MATCH (n) UNWIND labels(n) AS l RETURN DISTINCT l AS l")}
    assert not labels & {"Guest", "Person", "Booking", "Reservation", "Contact"}


def test_a_stay_states_its_room_dates_and_head_count_only(result: HotelResult) -> None:
    rows = stay_rows(result)
    for row in rows:
        assert set(row) == {"id", "room", "status", "arrive", "depart", "guests"}
        assert row["id"] == f"RS-{row['room']}-{row['arrive']}"
    trend_from = result.hotel.grms.trend_from.isoformat()
    assert min(r["depart"] for r in rows) > trend_from
    assert len(rows) == sum(s.depart > result.hotel.grms.trend_from for s in result.occupants.stays)


def test_no_guest_identity_in_the_streams(series_dir: Path) -> None:
    for path in sorted(series_dir.glob("*.parquet")):
        assert set(pd.read_parquet(path).columns) == {"timestamp", "stream_id", "value"}, path.name
    table = pd.read_csv(series_dir / "streams.csv")
    assert [c for c in table.columns if PERSONAL.search(str(c))] == []
    assert [s for s in table["stream_id"] if PERSONAL.search(str(s))] == []
    events = pd.read_parquet(series_dir / "room_events.parquet")
    assert set(events["stream_id"].astype(str).str.rsplit(".", n=1).str[-1]) == {
        "OCC",
        "ZN_SP",
        "OA_DMPR",
        "DEHUM",
        "DOOR",
    }


# --------------------------------------------------------------------------- the streams


def test_each_stream_noise_is_seeded_by_its_own_name(result: HotelResult, series: HotelSeries) -> None:
    seed = result.hotel.seed
    first = stream_noise(seed, "HTL-RISER-E-M-CHW", 500, 0.02)
    np.testing.assert_array_equal(first, stream_noise(seed, "HTL-RISER-E-M-CHW", 500, 0.02))
    assert not np.allclose(first, stream_noise(seed, "HTL-RISER-W-M-CHW", 500, 0.02))
    # Every published meter is its true reading times (1 + noise drawn from its own name alone),
    # so adding, dropping or reordering a stream never changes another stream's values.
    truth = meter_watts(result.hotel, result.layout.risers, result.actual.meters)
    assert set(truth) == {k for k, s in series.streams.items() if s.file == "meters.parquet"}
    for meter, watts in truth.items():
        expected = watts / 1000.0 * (1.0 + stream_noise(seed, meter, len(watts), NOISE["meter"]))
        np.testing.assert_allclose(series.hourly[meter], expected, atol=0.051, err_msg=meter)


def test_the_twin_is_deterministic(hotel: HotelScenario, hotel_weather: Weather, result: HotelResult) -> None:
    again = simulate_hotel(hotel, hotel_weather, counterfactuals=False)
    np.testing.assert_array_equal(again.actual.meters.building_chw_w, result.actual.meters.building_chw_w)
    np.testing.assert_array_equal(again.actual.balance.guest_rh, result.actual.balance.guest_rh)
    first, second = hotel_series(result), hotel_series(again)
    assert first.hourly.keys() == second.hourly.keys()
    for stream, values in first.hourly.items():
        np.testing.assert_array_equal(values, second.hourly[stream], err_msg=stream)
    pd.testing.assert_frame_equal(first.events, second.events)
    assert stay_rows(result) == stay_rows(again)
    assert hotel_day_profile_rows(result, first) == hotel_day_profile_rows(again, second)


# --------------------------------------------------------------------------- ground truth and reports


def test_each_planted_fault_leaves_its_evidence(result: HotelResult, series: HotelSeries) -> None:
    truth = {s["id"]: s for s in hotel_ground_truth(result, series)["scenarios"]}
    assert sorted(truth) == ["H1", "H2", "H6", "H7", "H8"]
    h1, h2, h6 = truth["H1"]["signature"], truth["H2"]["signature"], truth["H6"]["signature"]
    h7, h8 = truth["H7"]["signature"], truth["H8"]["signature"]
    assert h1["vacant_over_16h_below_80f_room_hours"] > 0
    assert truth["H1"]["impact"]["chw_kwh_th"] > 0
    assert h2["absences_not_set_back_within_20_min"] == h2["absences_over_20_min"] > 0
    assert h6["median_loaded_delta_t_k"] < h6["median_loaded_delta_t_outside_k"]
    assert truth["H6"]["impact"]["chw_kwh_th"] == 0 and truth["H6"]["impact"]["building_elec_kwh"] > 0
    assert h7["affected_vacant_hours_above_alarm_share"] > h7["other_vacant_hours_above_alarm_share"]
    assert h8["affected_door_open_hours_with_fan_coil_cooling"] > 0
    assert h8["other_balcony_door_open_hours_with_fan_coil_cooling"] == 0


def test_the_pool_cover_saves_only_in_its_hours_from_its_date_and_its_truth_says_so(
    result: HotelResult, series: HotelSeries
) -> None:
    hotel = result.hotel
    pool = [a.id for a in hotel.building.ahus].index("HTL-AHU-POOL")
    act, alt = result.actual.meters.ahu_w[:, pool], result.counterfactuals["I3"].ahu_w[:, pool]
    index = result.index
    covered = (index.date >= COVER_FROM) & ((index.hour < 7) | (index.hour >= 21))
    assert np.array_equal(act[~covered], alt[~covered])  # the unit's load changes nowhere else
    assert (act[covered] <= alt[covered]).all() and (act[covered] < alt[covered]).any()
    [fix] = hotel_ground_truth(result, series)["interventions"]
    saved = fix["savings"]
    assert fix["id"] == "I3" and fix["reporting"] == [COVER_FROM.isoformat(), END.isoformat()]
    assert saved["branch_meters_kwh_th"]["HTL-AHU-POOL-M-CHW"] == pytest.approx(
        float((alt - act)[covered].sum()) / 1000.0, abs=0.1
    )
    # Nothing else in the hotel changes, so the building meter saves the same chilled water.
    assert saved["chw_kwh_th"] == pytest.approx(saved["branch_meters_kwh_th"]["HTL-AHU-POOL-M-CHW"], abs=0.2)
    assert sum(fix["monthly_chw_savings_kwh_th"].values()) == pytest.approx(saved["chw_kwh_th"], abs=1.0)
    assert "## Work orders" in hotel_ground_truth_markdown(hotel_ground_truth(result, series))


def test_the_work_order_is_in_the_graph_approved_and_applied_to_the_pool_unit(db: relate.Connection) -> None:
    rows = _rows(
        db,
        "MATCH (i:Intervention) OPTIONAL MATCH (i)-[:APPLIED_TO]->(x) "
        "RETURN i.id AS id, i.status AS status, i.simulated AS simulated, toString(i.start) AS start, "
        "i.mv_reporting_start AS reporting, i.param_hours AS hours, collect(x.id) AS applied",
    )
    assert [{**r, "applied": sorted(r["applied"])} for r in rows] == [
        {
            "id": "I3",
            "status": "approved",
            "simulated": True,
            "start": COVER_FROM.isoformat(),
            "reporting": COVER_FROM.isoformat(),
            "hours": "00:00-07:00, 21:00-24:00",
            "applied": ["HTL-AHU-POOL", "HTL-POOL"],
        }
    ]


def test_the_reports_are_labelled_simulated_and_cite_their_references(
    result: HotelResult, series: HotelSeries
) -> None:
    truth, calib = hotel_ground_truth(result, series), hotel_calibration(result)
    assert truth["simulated"] is True and calib["simulated"] is True
    assert set(calib["intensity"]) == {"district_cooling", "own_air_cooled_plant", "delivered"}
    for markdown in (hotel_ground_truth_markdown(truth), hotel_calibration_markdown(calib)):
        assert markdown.splitlines()[2].startswith("> Simulated data.")
        assert "addendum bk" in markdown
    calibration = hotel_calibration_markdown(calib)
    assert all(ref["source"] in calibration for ref in calib["references"].values())


@pytest.mark.data
@pytest.mark.skipif(not CAMPUS_WEATHER.exists(), reason="campus weather drivers not built")
def test_the_committed_calibration_comes_from_the_code() -> None:
    hotel = load_hotel_scenario()
    weather = read_weather(CAMPUS_WEATHER, hotel.weather_station.id)
    calib = hotel_calibration(simulate_hotel(hotel, weather, counterfactuals=False))
    committed = json.loads((REPO / "reports" / "twin" / "hotel_calibration.json").read_text("utf-8"))
    assert json.loads(json.dumps(calib)) == committed
    assert all(c["inside"] for c in calib["checks"] if c["metric"].startswith("EUI"))
