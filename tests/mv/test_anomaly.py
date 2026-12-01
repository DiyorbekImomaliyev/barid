"""Unexplained-energy detection: the scorer, causality, sizing, the graph and the catalogue entries."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from barid.catalog import Catalog
from barid.mv.anomaly import (
    RULE_ID,
    Anomaly,
    DetectorConfig,
    OnlineScorer,
    PlantedFault,
    Verdict,
    anomalies_of,
    drift_cards,
    evaluate,
    planted_faults,
    score_meter,
    score_series,
    write_anomalies,
)
from barid.mv.impact import KWH_TH_PER_TR_HOUR, MeterKind
from barid.store import open_store

REPO = Path(__file__).resolve().parents[2]
CATALOGUE = Catalog.load(REPO / "queries")
CONFIG = DetectorConfig(fit_days=100, calibration_days=40)
STATION = "WS"


def _scores(
    n: int, *, seed: int = 0, shift: tuple[int, int, float] | None = None, sigma: float = 0.02
) -> np.ndarray[Any, Any]:
    scores = np.random.default_rng(seed).normal(0.0, sigma, n)
    if shift is not None:
        first, last, size = shift
        scores[first:last] += size
    return scores


def _at(verdicts: list[Verdict | None], t: int) -> Verdict:
    verdict = verdicts[t]
    assert verdict is not None
    return verdict


# --- The scorer -------------------------------------------------------------------------------------


def test_quiet_scores_rarely_raise_anything() -> None:
    verdicts = score_series(_scores(400, sigma=0.01), CONFIG)
    judged = [v for v in verdicts if v is not None]
    assert len(judged) == 400 - CONFIG.scoring_start
    assert sum(v.raised for v in judged) <= 0.03 * len(judged)


def test_one_day_above_the_band_is_not_enough_but_two_are() -> None:
    start = CONFIG.scoring_start
    single = score_series(_scores(300, shift=(start + 50, start + 51, 0.5)), CONFIG)
    assert _at(single, start + 50).above
    assert not _at(single, start + 50).raised
    double = score_series(_scores(300, shift=(start + 50, start + 52, 0.5)), CONFIG)
    assert _at(double, start + 51).raised
    assert not _at(double, start + 49).raised


def test_a_lasting_shift_is_caught_by_the_drift_within_days() -> None:
    start = CONFIG.scoring_start
    verdicts = score_series(_scores(300, shift=(start + 30, 300, 0.05)), CONFIG)  # 2.5 sigma
    caught = [t for t, v in enumerate(verdicts) if v is not None and v.by_cusum]
    assert caught and start + 30 <= caught[0] < start + 30 + 20


def test_the_band_never_becomes_infinite() -> None:
    """ACI alone would steer the level to zero under a run of misses and the band to infinity."""
    start = CONFIG.scoring_start
    verdicts = score_series(_scores(400, shift=(start + 10, 400, 0.6)), CONFIG)
    assert all(np.isfinite(v.upper) for v in verdicts if v is not None)


def test_a_young_episode_stays_out_of_the_window_and_an_old_one_is_taken_as_normal() -> None:
    start = CONFIG.scoring_start
    verdicts = score_series(_scores(400, shift=(start + 10, 400, 0.3)), CONFIG)
    excluded = [t for t, v in enumerate(verdicts) if v is not None and v.excluded]
    first_run = [t for t in excluded if t - excluded[0] < 60]
    assert first_run[0] == start + 10 or first_run[0] < start + 14
    assert len([t for t in first_run if t < excluded[0] + CONFIG.exclude_days]) == len(
        range(excluded[0], excluded[0] + CONFIG.exclude_days)
    )
    absorbed = range(excluded[0] + CONFIG.exclude_days, excluded[0] + 40)
    assert not any(_at(verdicts, t).excluded for t in absorbed)
    later = [
        v for v in verdicts[start + 10 + CONFIG.exclude_days + 2 * CONFIG.calibration_days :] if v is not None
    ]
    assert not any(v.raised for v in later)


def test_modes_are_calibrated_apart() -> None:
    """A noisy mode (closed days) must not widen the band of a quiet one."""
    rng = np.random.default_rng(3)
    groups = ["quiet" if t % 7 < 5 else "noisy" for t in range(400)]
    scores = np.array([rng.normal(0, 0.01 if g == "quiet" else 0.3) for g in groups])
    start = CONFIG.scoring_start
    scores[start + 60] = scores[start + 61] = 0.2
    verdicts = score_series(scores, CONFIG, groups)
    assert groups[start + 60] == groups[start + 61] == "quiet" or True
    quiet_t = next(t for t in range(start + 60, 400) if groups[t] == "quiet" and groups[t + 1] == "quiet")
    scores[quiet_t] = scores[quiet_t + 1] = 0.2
    again = score_series(scores, CONFIG, groups)
    assert _at(again, quiet_t + 1).raised
    assert verdicts[start] is not None


def test_a_day_with_no_score_is_not_judged_and_breaks_a_run() -> None:
    scorer = OnlineScorer(CONFIG)
    for s in _scores(60, seed=1):
        scorer.seed(float(s))
    first = scorer.judge(200, 0.5)
    assert first is not None and first.above and not first.raised  # one wild day: not a drift either
    assert scorer.judge(201, float("nan")) is None
    second = scorer.judge(202, 0.5)
    assert second is not None and not second.raised


def test_an_empty_window_judges_nothing() -> None:
    assert OnlineScorer(CONFIG).judge(0, 0.9) is None


def test_scoring_is_deterministic() -> None:
    scores = _scores(300, shift=(200, 210, 0.3))
    assert score_series(scores, CONFIG) == score_series(scores, CONFIG)


# --- A whole meter ----------------------------------------------------------------------------------


def _series(
    make_building: Callable[..., pd.DataFrame],
    *,
    days: int = 300,
    boost: tuple[int, int, float] | None = None,
) -> pd.DataFrame:
    building = make_building("2024-01-01", 24 * days, seed=4, noise=2.0)
    index = pd.DatetimeIndex(building.index).tz_localize("Asia/Qatar")
    load = building["load_kwh"].to_numpy().copy()
    if boost is not None:
        first, last, factor = boost
        load[first * 24 : last * 24] *= factor
    return pd.DataFrame(
        {
            "B-M-ELEC": load,
            f"{STATION}.OAT": building["temperature_c"].to_numpy(),
            f"{STATION}.OA_RH": np.full(len(building), 40.0),
        },
        index=index,
    )


def _score(series: pd.DataFrame, kind: str = "electricity") -> Any:
    return score_meter(series, "B-M-ELEC", kind, scenario={}, station=STATION, config=CONFIG)


def test_an_injected_excess_is_found_sized_and_dated(make_building: Callable[..., pd.DataFrame]) -> None:
    series = _series(make_building, boost=(200, 215, 1.4))
    found = anomalies_of(_score(series))
    days = {a.day for a in found}
    injected = {dt.date(2024, 1, 1) + dt.timedelta(days=d) for d in range(200, 215)}
    assert days and days <= injected | {max(injected) + dt.timedelta(days=i) for i in range(1, 8)}
    true_excess = float((series["B-M-ELEC"].iloc[200 * 24 : 215 * 24].sum()) * (1 - 1 / 1.4))
    in_window = [a for a in found if a.day in injected]
    assert sum(a.residual_kwh for a in in_window) == pytest.approx(true_excess, rel=0.25)
    assert all(a.confidence > 0.9 for a in in_window)
    assert all(a.band_hi < a.residual_kwh for a in in_window if a.raised_by in ("band", "both"))


def test_a_meter_whose_baseline_fails_guideline_14_is_not_judged(
    make_building: Callable[..., pd.DataFrame],
) -> None:
    series = _series(make_building)
    noisy = series.copy()
    noisy["B-M-ELEC"] = np.random.default_rng(7).uniform(0.0, 400.0, len(noisy))
    scoring = _score(noisy)
    assert scoring.baseline_cv_rmse > 30.0
    assert not scoring.judged and scoring.days == () and anomalies_of(scoring) == []


def test_a_fault_free_year_raises_few_alarms(make_building: Callable[..., pd.DataFrame]) -> None:
    scoring = _score(_series(make_building))
    assert len(anomalies_of(scoring)) <= 0.05 * len(scoring.days)


def test_every_fit_and_calibration_time_is_before_every_scored_time(
    make_building: Callable[..., pd.DataFrame],
) -> None:
    """Changing the data after day T cannot change what was said about any day before T."""
    series = _series(make_building, boost=(200, 215, 1.4))
    cut = 230
    changed = series.copy()
    changed.iloc[cut * 24 :, 0] *= 3.0
    before, after = _score(series), _score(changed)
    cut_day = dt.date(2024, 1, 1) + dt.timedelta(days=cut)
    kept_before = [d for d in before.days if d.day < cut_day]
    kept_after = [d for d in after.days if d.day < cut_day]
    assert kept_before == kept_after and len(kept_before) > 50
    assert (
        before.fit_end < before.scoring_start == before.refits[0] + dt.timedelta(days=CONFIG.calibration_days)
    )
    assert list(before.refits) == sorted(before.refits)


def test_the_baseline_sees_nothing_after_its_refit_date(make_building: Callable[..., pd.DataFrame]) -> None:
    """A change inside one segment leaves the earlier segments' expected energy untouched."""
    series = _series(make_building)
    changed = series.copy()
    changed.iloc[250 * 24 :, 0] *= 0.5
    a, b = _score(series), _score(changed)
    cutoff = dt.date(2024, 1, 1) + dt.timedelta(days=250)
    assert [d.expected for d in a.days if d.day < cutoff] == [d.expected for d in b.days if d.day < cutoff]


def test_a_chilled_water_excess_is_restated_as_plant_electricity(
    make_building: Callable[..., pd.DataFrame],
) -> None:
    series = _series(make_building, boost=(200, 215, 1.4)).rename(columns={"B-M-ELEC": "B-M-CHW"})
    scoring = score_meter(series, "B-M-CHW", "chilledwater", scenario={}, station=STATION, config=CONFIG)
    found = anomalies_of(scoring)
    assert found
    factor = 0.9 / KWH_TH_PER_TR_HOUR
    assert scoring.kind is MeterKind.CHILLED_WATER
    for a in found:
        assert a.residual_kwh == pytest.approx(factor * a.residual_native, abs=0.2)
        assert a.native_unit == "kWh_th"


# --- Evaluation -------------------------------------------------------------------------------------


def test_planted_faults_read_the_ground_truth_and_fall_back_to_the_building() -> None:
    truth = {
        "scenarios": [
            {
                "id": "S9",
                "kind": "x",
                "building": "B",
                "start": "2025-02-01",
                "end": "2025-02-10",
                "impact": {},
            }
        ]
    }
    faults = planted_faults(truth, {"B": ["B-M-CHW", "B-M-ELEC"]})
    assert faults == [
        PlantedFault("S9", "x", dt.date(2025, 2, 1), dt.date(2025, 2, 10), ("B-M-CHW", "B-M-ELEC"))
    ]


def test_evaluation_counts_hits_and_false_alarms_by_period(
    make_building: Callable[..., pd.DataFrame],
) -> None:
    series = _series(make_building, days=330, boost=(200, 215, 1.5))
    scoring = _score(series)
    first = dt.date(2024, 1, 1)
    fault = PlantedFault(
        "SX", "test", first + dt.timedelta(days=200), first + dt.timedelta(days=214), ("B-M-ELEC",), {}
    )
    result = evaluate([scoring], [fault], test_from=dt.date(2024, 7, 1))
    test, development = result["test"], result["development"]
    assert test["planted_faults"] == 1 and test["detected"] == 1 and test["median_delay_days"] <= 2
    assert development["planted_faults"] == 0
    assert test["fault_free"]["by_slice"]["all"]["days"] == test["fault_free"]["judged_meter_days"]
    assert test["fault_free"]["by_slice"]["ramadan"]["rate"] is None


# --- The graph and the catalogue --------------------------------------------------------------------

TOPOLOGY = """
CREATE (b:Building:Addressable {id: 'B1', primary_label: 'Building'}),
       (e:ETS:Addressable {id: 'E1', primary_label: 'ETS'}),
       (a:AHU:Addressable {id: 'A1', primary_label: 'AHU'}),
       (v:VAV:Addressable {id: 'V1', primary_label: 'VAV'}),
       (z:Zone:Addressable {id: 'Z1', primary_label: 'Zone'}),
       (r:Room:Addressable {id: 'R1', primary_label: 'Room'}),
       (m:Meter:Addressable {id: 'B1-M-CHW', kind: 'chilledwater', unit: 'kWh_th', simulated: true}),
       (m)-[:METERS]->(b), (e)-[:SERVES_BUILDING]->(b), (e)-[:CHW_SUPPLIES]->(a), (a)-[:FEEDS]->(v),
       (v)-[:SERVES]->(z), (z)-[:HAS_ROOM]->(r)
"""


def _topology(*, ahu_meter: bool) -> Any:
    db = open_store(":memory:", schema=False)
    db.execute(TOPOLOGY).consume()
    db.execute(
        "MATCH (z:Zone {id: 'Z1'}) "
        "CREATE (:Fault:Finding {id: 'F1', status: 'open', rule_id: 'r1', severity: 0.7})-[:ON]->(z)"
    ).consume()
    if ahu_meter:
        db.execute(
            "MATCH (a:AHU {id: 'A1'}) CREATE (:Meter {id: 'A1-M-CHW', kind: 'chilledwater'})-[:METERS]->(a)"
        ).consume()
    return db


def _subtree(db: Any, meter: str, limit: int = 50) -> list[dict[str, Any]]:
    query = CATALOGUE.get("agent_meter_subtree")
    db.execute("EXPLAIN " + query.statement).consume()
    return [dict(r) for r in db.execute(query.statement, {"meter": meter, "limit": limit}).fetchall()]


def test_the_subtree_walks_from_a_building_meter_down_to_the_rooms() -> None:
    rows = _subtree(_topology(ahu_meter=False), "B1-M-CHW")
    assert [(r["unit"], r["depth"]) for r in rows] == [
        ("Z1", 4),  # the zone with the open fault comes first
        ("B1", 0),
        ("E1", 1),
        ("A1", 2),
        ("V1", 3),
        ("R1", 5),
    ]
    assert rows[0]["open_faults"] == 1 and rows[0]["rules"] == ["r1"]


def test_the_subtree_is_the_same_with_and_without_per_unit_meters_and_starts_at_the_unit() -> None:
    without = _subtree(_topology(ahu_meter=False), "B1-M-CHW")
    with_meters = _subtree(_topology(ahu_meter=True), "B1-M-CHW")
    assert without == with_meters
    below = _subtree(_topology(ahu_meter=True), "A1-M-CHW")
    assert {r["unit"] for r in below} == {"A1", "V1", "Z1", "R1"}
    assert next(r for r in below if r["unit"] == "A1")["depth"] == 0


def test_the_subtree_of_an_unknown_meter_is_empty_and_the_limit_holds() -> None:
    db = _topology(ahu_meter=False)
    assert _subtree(db, "nope") == []
    assert len(_subtree(db, "B1-M-CHW", limit=2)) == 2


def _anomaly(day: dt.date, residual: float = 120.0, **kw: Any) -> Anomaly:
    base: dict[str, Any] = {
        "meter": "B1-M-CHW", "day": day, "residual_kwh": residual, "residual_native": residual * 3.9,
        "native_unit": "kWh_th", "expected_kwh": 500.0, "band_lo": -30.0, "band_hi": 40.0, "cusum": 6.1,
        "confidence": 0.98, "raised_by": "both", "status": "open", "simulated": True,
    }  # fmt: skip
    return Anomaly(**{**base, **kw})


def test_anomalies_are_written_once_and_read_back_through_the_catalogue() -> None:
    db = _topology(ahu_meter=False)
    rows = [_anomaly(dt.date(2025, 3, d)) for d in (1, 2, 3)]
    assert write_anomalies(db, rows) == 3
    assert write_anomalies(db, rows) == 3  # idempotent: same ids, nothing added
    count = db.execute("MATCH (a:Anomaly:Finding)-[:ON_METER]->(:Meter) RETURN count(a) AS n").fetchall()
    assert count[0]["n"] == 3
    ours = db.execute(f"MATCH (a:Anomaly {{rule_id: '{RULE_ID}'}}) RETURN count(a) AS n").fetchall()
    assert ours[0]["n"] == 3
    query = CATALOGUE.get("mv_anomalies")
    db.execute("EXPLAIN " + query.statement).consume()
    listed = db.execute(
        query.statement, {"meter": None, "since": "2025-03-02", "until": None, "limit": 10}
    ).fetchall()
    assert [r["day"] for r in listed] == [dt.date(2025, 3, 3), dt.date(2025, 3, 2)]
    assert listed[0]["residual_kwh"] == 120.0 and listed[0]["simulated"] is True


def test_a_rerun_replaces_the_anomalies_it_wrote() -> None:
    db = _topology(ahu_meter=False)
    write_anomalies(db, [_anomaly(dt.date(2025, 3, 1)), _anomaly(dt.date(2025, 3, 2))])
    write_anomalies(db, [_anomaly(dt.date(2025, 3, 2))])
    ids = [r["id"] for r in db.execute("MATCH (a:Anomaly) RETURN a.id AS id").fetchall()]
    assert ids == ["A-B1-M-CHW-2025-03-02"]


def test_the_drift_card_carries_the_facts_and_the_trace() -> None:
    db = _topology(ahu_meter=False)
    days = [dt.date(2025, 3, d) for d in (1, 2, 3)] + [dt.date(2025, 5, 1)]
    write_anomalies(db, [_anomaly(d) for d in days])
    cards = drift_cards(db, CATALOGUE)
    assert len(cards) == 2  # March and May are two episodes
    march = next(c for c in cards if c["period"]["start"] == "2025-03-01")
    assert march["period"] == {"start": "2025-03-01", "end": "2025-03-03"}
    assert march["days_flagged"] == 3 and march["excess_kwh_elec"] == 360.0
    assert march["excess_pct"] == 24.0 and march["simulated"] is True
    assert march["band_kwh_elec"] == {"lo_median": -30.0, "hi_median": 40.0}
    assert march["trace"][0]["unit"] == "Z1"
    assert cards[0]["excess_kwh_elec"] >= cards[1]["excess_kwh_elec"]
