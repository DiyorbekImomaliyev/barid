"""Rules v2 on the campus: the weather-aware zone comfort rule, the ETS energy balance, silent
streams as data gaps, and the stream-health catalogue query."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd
import relate

from barid.catalog import Catalog
from barid.fdd.binding import Binding
from barid.fdd.config import FddConfig, WeatherThresholds
from barid.fdd.engine import _Weather, _with_weather  # pyright: ignore[reportPrivateUsage]
from barid.fdd.episodes import Episode, find_episodes
from barid.fdd.gaps import StreamRef, find_gaps
from barid.fdd.rules import RuleInput, rules_for
from barid.fdd.series import FrameSource
from barid.fdd.writer import write_gaps

TZ = "Asia/Qatar"
PLAIN = FddConfig()
AWARE = FddConfig(weather=WeatherThresholds(aware=True))
QUARTER = pd.Timedelta(minutes=15)
ADDRESSABLE = "MATCH (n) WHERE n.id IS NOT NULL SET n:Addressable"
CATALOG = Catalog.load(Path(__file__).resolve().parents[2] / "queries")


def _episodes(
    rule_id: str, frame: pd.DataFrame, params: Mapping[str, object], config: FddConfig = PLAIN
) -> list[Episode]:
    (rule,) = rules_for([rule_id])
    columns = [c for c in frame.columns if c in rule.roles or c in ("oat", "oa_wbt")]
    verdict = rule.condition(RuleInput(frame[columns], params, config, QUARTER))
    assert verdict.evaluable.dtype == bool
    return find_episodes(verdict.condition, verdict.excess, QUARTER, rule.persistence(config))


def _index(days: float, start: str = "2025-07-01 06:00") -> pd.DatetimeIndex:
    return pd.date_range(pd.Timestamp(start, tz=TZ), periods=int(days * 96), freq=QUARTER)


# --- zone_too_warm: a hot, humid hour is not a fault by itself ----------------------------------


def _warm_zone(temp: float, oat: float) -> pd.DataFrame:
    index = _index(0.5)
    return pd.DataFrame({"zone_temp": temp, "fan": 1.0, "oat": oat}, index=index)


def test_zone_too_warm_fires_in_design_weather_and_is_a_safety_floor() -> None:
    (rule,) = rules_for(["zone_too_warm"])
    assert rule.safety_floor and not rule.default
    design = {"setpoint_c": 24.0, "design_oat_c": 45.0}
    assert len(_episodes("zone_too_warm", _warm_zone(27.0, 40.0), design, AWARE)) == 1
    assert _episodes("zone_too_warm", _warm_zone(25.0, 40.0), design, AWARE) == []


def test_zone_too_warm_is_not_judged_beyond_the_design_condition() -> None:
    hot_hour = {"setpoint_c": 24.0, "design_oat_c": 45.0}
    assert _episodes("zone_too_warm", _warm_zone(27.0, 46.5), hot_hour, AWARE) == []
    humid = _warm_zone(27.0, 40.0).assign(oa_wbt=31.0)
    assert _episodes("zone_too_warm", humid, {**hot_hour, "design_oa_wbt_c": 30.0}, AWARE) == []
    # a run that is not weather-aware judges every hour
    assert len(_episodes("zone_too_warm", _warm_zone(27.0, 46.5), hot_hour, PLAIN)) == 1


def test_a_weather_aware_run_gives_the_binding_its_outdoor_air_and_design_value(
    campus: relate.Connection,
) -> None:
    index = pd.date_range(pd.Timestamp("2024-01-01", tz=TZ), periods=24 * 400, freq="h")
    oat = pd.Series(30.0 + 10.0 * np.sin(np.arange(len(index)) / 24.0 / 58.0), index=index)
    source = FrameSource(pd.DataFrame({"W.OAT": oat}))
    (rule,) = rules_for(["zone_too_warm"])
    binding = Binding(rule, "Z1", {"zone_temp": "z1_temp"}, {"oat_stream": "W.OAT", "wbt_stream": "W.NONE"})
    frame = pd.DataFrame({"zone_temp": 24.0}, index=index[-48:])
    judged, out = _with_weather(binding, frame, _Weather(campus, source, AWARE))
    assert list(out.columns) == ["zone_temp", "oat"]
    first_year = oat[oat.index < index[0] + pd.Timedelta(days=365)]
    assert judged.params["design_oat_c"] == float(first_year.quantile(0.996))
    assert "design_oa_wbt_c" not in judged.params


# --- ets_energy_balance -------------------------------------------------------------------------


def _ets(meter_factor: float) -> pd.DataFrame:
    index = _index(3, start="2025-07-01 00:00")
    flow, delta_t = 20.0, 6.0
    kwh_per_hour = flow * 4.19 * delta_t
    meter = pd.Series(np.where(index.minute == 0, kwh_per_hour * meter_factor, np.nan), index=index)
    return pd.DataFrame(
        {"chws_temp": 6.5, "chwr_temp": 6.5 + delta_t, "chw_flow": flow, "chw_meter": meter}, index=index
    )


def test_ets_energy_balance_fires_when_the_meter_disagrees_with_the_ets() -> None:
    (rule,) = rules_for(["ets_energy_balance"])
    assert rule.default and not rule.safety_floor
    episodes = _episodes("ets_energy_balance", _ets(1.5), {"tz": TZ})
    assert len(episodes) == 1 and episodes[0].excess > 0.1


def test_ets_energy_balance_quiet_when_the_two_agree_or_a_day_is_short() -> None:
    assert _episodes("ets_energy_balance", _ets(1.05), {"tz": TZ}) == []
    short = _ets(1.5)
    short.loc[short.index.hour >= 12, "chw_meter"] = np.nan
    assert _episodes("ets_energy_balance", short, {"tz": TZ}) == []


# --- Silent streams ------------------------------------------------------------------------------


def _streams() -> FrameSource:
    index = pd.date_range(pd.Timestamp("2025-03-01", tz=TZ), periods=72, freq="h")
    steady = pd.Series(1.0, index=index)
    holed = steady.copy()
    holed.iloc[10:20] = np.nan
    stops = steady.copy()
    stops.iloc[-8:] = np.nan
    return FrameSource(pd.DataFrame({"chws": steady, "chwr": holed, "chw_flow": stops}))


REFS = [
    StreamRef("P-chws", "chws", "point", "E1", "ETS"),
    StreamRef("P-chwr", "chwr", "point", "E1", "ETS"),
    StreamRef("P-chw_flow", "chw_flow", "point", "E1", "ETS"),
    StreamRef("P-missing", "nowhere", "point", None),
]


def test_silent_streams_are_found_on_their_own_record(campus: relate.Connection) -> None:
    gaps, missing = find_gaps(campus, _streams(), PLAIN, refs=REFS)
    assert missing == 1
    found = {(g.ref.node, g.hours, g.open) for g in gaps}
    assert found == {("P-chwr", 10.0, False), ("P-chw_flow", 8.0, True)}


def test_gaps_are_written_as_data_gap_findings_and_cleared(campus: relate.Connection) -> None:
    campus.execute(ADDRESSABLE).consume()
    gaps, _ = find_gaps(campus, _streams(), PLAIN, refs=REFS)
    assert write_gaps(campus, gaps, [r.stream for r in REFS], PLAIN) == {"gaps": 2}
    rows = campus.execute(
        "MATCH (g:DataGap:Finding)-[:ON]->(e:ETS) "
        "RETURN g.stream_id AS s, g.status AS status, g.reason AS reason, g.silent_hours AS h, "
        "g.resolved_at IS NULL AS unresolved ORDER BY s"
    ).fetchall()
    assert [dict(r) for r in rows] == [
        {"s": "chw_flow", "status": "open", "reason": "silent", "h": 8.0, "unresolved": True},
        {"s": "chwr", "status": "resolved", "reason": "silent", "h": 10.0, "unresolved": False},
    ]
    query = CATALOG.get("agent_stream_health").statement
    health = {r["stream"]: r for r in campus.execute(query, {"id": "E1", "limit": 50}).fetchall()}
    assert health["P-chw_flow"]["health"] == "silent" and health["P-chw_flow"]["open_gaps"] == 1
    assert health["P-chwr"]["health"] == "unknown" and len(health["P-chwr"]["gaps"]) == 1
    assert health["P-chws"]["gaps"] == []
    write_gaps(campus, [], [r.stream for r in REFS], PLAIN)
    assert campus.execute("MATCH (g:DataGap) RETURN count(g) AS n").single()["n"] == 0


def test_stream_health_of_one_point(campus: relate.Connection) -> None:
    campus.execute(ADDRESSABLE).consume()
    query = CATALOG.get("agent_stream_health").statement
    (row,) = campus.execute(query, {"id": "P-chws", "limit": 10}).fetchall()
    assert (row["stream"], row["kind"], row["of"], row["health"]) == ("P-chws", "point", "E1", "unknown")
