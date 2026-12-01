"""End to end on the fixture campus: bind, judge, grade and write faults into the graph."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd
import relate

from barid.catalog import Catalog
from barid.fdd.config import FddConfig
from barid.fdd.engine import fault_records, run_rules
from barid.fdd.rules import rules_for
from barid.fdd.series import FrameSource
from barid.fdd.writer import downstream_zones, iso_datetime, write_run

Frame = Callable[..., pd.DataFrame]
CONFIG = FddConfig()
CATALOG = Catalog.load(Path(__file__).resolve().parents[2] / "queries")


def _capacity_fault(frame: pd.DataFrame) -> pd.DataFrame:
    late = frame.index >= frame.index[0] + pd.Timedelta(hours=1)
    frame.loc[late, "ccv_cmd"] = 1.0
    frame.loc[late, "sat"] = frame["sat_sp"] + 3.5
    return frame


def test_run_reports_unbound_rules_and_missing_streams(
    campus: relate.Connection, frame_factory: Frame
) -> None:
    campus.execute("MATCH (e:Event {kind: 'ramadan'}) DETACH DELETE e").consume()
    result = run_rules(campus, FrameSource(frame_factory().drop(columns="chws")), CONFIG)
    assert "ahu_cooling_ramadan_offhours" in result.unbound
    assert [b.rule.id for b, _ in result.no_data] == ["ets_low_delta_t"]
    assert result.start is not None and result.end is not None
    assert all(d.evaluable_minutes >= 0 for d in result.detections)


def test_faults_are_written_with_links_zones_and_zoned_times(
    campus: relate.Connection, frame_factory: Frame
) -> None:
    rules = rules_for(["ahu_sat_high_cooling_saturated", "zone_too_cold"])
    result = run_rules(campus, FrameSource(_capacity_fault(frame_factory())), CONFIG, rules=rules)
    records = fault_records(result, CONFIG)
    assert [r.rule.id for r in records] == ["ahu_sat_high_cooling_saturated"]
    assert records[0].status == "open" and records[0].resolved_at is None
    assert write_run(campus, result, records, CONFIG) == {"rules": 2, "faults": 1}

    row = campus.execute(
        """
        MATCH (f:Fault)-[:ON]->(eq), (f)-[:DETECTED_BY]->(r:Rule)
        RETURN f, eq.id AS eq, r.id AS rule, f.first_seen.timezone AS tz,
               COLLECT { MATCH (f)-[:SYMPTOM_IN]->(z:Zone) RETURN z.id ORDER BY z.id } AS zones
        """
    ).single()
    fault = row["f"].properties
    assert (row["eq"], row["rule"], row["tz"], row["zones"]) == (
        "A1",
        "ahu_sat_high_cooling_saturated",
        "Asia/Qatar",
        ["Z1", "Z2"],
    )
    assert fault["status"] == "open"
    assert isinstance(fault["severity"], float) and 0 < fault["severity"] <= 1
    assert fault["code"] == "APAR-R19" and "Z1, Z2" in fault["note"]
    rule = campus.execute(
        "MATCH (r:Rule {id: 'zone_too_cold'}) RETURN r.title AS t, r.thresholds AS th, r.phrase AS p"
    ).single()
    assert rule["t"] and '"persistence_min": 60' in rule["th"]
    assert rule["p"] == "too cold", "the phrase comes from the rule file's front matter"

    write_run(campus, result, records, CONFIG)
    assert campus.execute("MATCH (f:Fault) RETURN count(f) AS n").single()["n"] == 1

    healthy = run_rules(campus, FrameSource(frame_factory()), CONFIG, rules=rules)
    write_run(campus, healthy, fault_records(healthy, CONFIG), CONFIG)
    assert campus.execute("MATCH (f:Fault) RETURN count(f) AS n").single()["n"] == 0


def test_faults_from_different_scenarios_coexist(campus: relate.Connection, frame_factory: Frame) -> None:
    rules = rules_for(["ahu_sat_high_cooling_saturated"])
    result = run_rules(campus, FrameSource(_capacity_fault(frame_factory())), CONFIG, rules=rules)
    for scenario in ("a", "b"):
        write_run(campus, result, fault_records(result, CONFIG, scenario=scenario), CONFIG, scenario=scenario)
    ids = [r["id"] for r in campus.execute("MATCH (f:Fault) RETURN f.id AS id ORDER BY id").fetchall()]
    assert [i.split(":")[0] for i in ids] == ["a", "b"]


def test_old_cases_are_resolved(campus: relate.Connection, frame_factory: Frame) -> None:
    faulty = _capacity_fault(frame_factory(hours=6))
    quiet = frame_factory(start="2026-01-20 06:00", hours=6)
    frame = pd.concat([faulty, quiet])
    rules = rules_for(["ahu_sat_high_cooling_saturated"])
    result = run_rules(campus, FrameSource(frame, tz="Asia/Qatar"), CONFIG, rules=rules)
    (record,) = fault_records(result, CONFIG)
    assert record.status == "resolved"
    assert record.resolved_at == record.case.last_seen + pd.Timedelta(minutes=1)
    write_run(campus, result, [record], CONFIG)
    row = campus.execute(
        "MATCH (f:Fault) RETURN f.status AS status, f.resolved_at > f.last_seen AS after, "
        "f.resolved_at.timezone AS tz"
    ).single()
    assert dict(row) == {"status": "resolved", "after": True, "tz": "Asia/Qatar"}
    check = CATALOG.get("check_fault_resolution").statement
    assert campus.execute(check).fetchall() == []
    campus.execute("MATCH (f:Fault) SET f.status = 'open'").consume()
    assert len(campus.execute(check).fetchall()) == 1, "an open fault must not carry resolved_at"


def test_downstream_zones_and_iso(campus: relate.Connection) -> None:
    zones = downstream_zones(campus, ["E1", "A1", "V2", "Z1"])
    assert zones == {"A1": ["Z1", "Z2"], "E1": ["Z1", "Z2"], "V2": ["Z2"], "Z1": ["Z1"]}
    assert downstream_zones(campus, []) == {}
    assert iso_datetime(pd.Timestamp("2026-03-01 08:00", tz="Asia/Qatar")).endswith("+03:00[Asia/Qatar]")
    assert iso_datetime(pd.Timestamp("2018-06-01 08:00", tz="UTC-06:00")) == "2018-06-01T08:00:00-06:00"
