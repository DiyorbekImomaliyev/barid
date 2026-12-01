"""Unexplained energy: notice when a meter uses more than its baseline explains, and say how sure.

The method, in the order the data flows:

1. **Baseline.** A calendar-aware TOWT model per meter (the family M&V uses) is fitted on the
   first ``fit_days`` days. Which of three declared candidates it is (time of week, plus the
   operating calendar, plus outdoor humidity) is chosen by a forward validation inside that
   window, so a model that only looks good in-sample (humidity, in a window that never saw the
   humid months) is not picked. Every ``calibration_days`` the same candidate is refitted on
   all earlier days, leaving out the days the detector had flagged so a fault is not learned
   as normal. The hours of a day add up to its expected energy; ``actual - expected`` is the
   day's residual.
2. **Score.** The residual is divided by ``expected + floor`` so a big building and a small one
   are judged on the same scale; the floor (a share of the median fitted day) stops a near-zero
   day from blowing the score up.
3. **Band.** Adaptive conformal inference (Gibbs and Candes, 2021) puts an upper limit on the
   score: the conformal quantile of the last ``calibration_days`` unflagged days (so a fault
   cannot teach the band to accept it), at a level the miscoverage target ``alpha`` steers
   online. The scores in that window were each computed by the model then in force, from data
   that model had not seen, so they are honest out-of-sample residuals.
4. **Drift.** A one-sided CUSUM on the same scores, standardised by the window's median and MAD,
   catches a small shift that never leaves the band.
5. **Raise.** A day raises an anomaly when it and the day before are both above the band
   (persistence, like the delay in APAR) or the CUSUM is over its threshold. Every threshold is
   fixed in :class:`DetectorConfig` before any score is looked at.

Causality is the point of the design, so it is also what the tests prove: each model sees only
days before its refit date, each calibration window holds only earlier days, so every fit and
calibration timestamp is earlier than every scored timestamp, and changing the data after day
*t* cannot change what was said about day *t* or earlier.

Size is reported in kWh of electricity first: a chilled-water meter's excess is thermal energy,
restated as plant electricity at the factor M&V uses (:mod:`barid.mv.impact`); the native
amount stays beside it. Only an upward excess raises an anomaly (more than explained); a day
well below the baseline is what a verified saving looks like, not a fault.

Limits, stated: a fault that was already present in the first ``fit_days`` days is part of
what the baseline calls normal and cannot be found; a lasting step up is flagged until the
flagged days are accepted by a person (there is no auto-acceptance), and the calibration window
stops adapting to it meanwhile.
"""

from __future__ import annotations

import calendar
import datetime as dt
import math
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import relate

from barid.catalog import Catalog
from barid.features.calendar import QATAR
from barid.features.psychro import humidity_ratio
from barid.mv.campus import campus_modes
from barid.mv.impact import MeterKind, impact, meter_unit
from barid.mv.towt import ModalTOWTFit, fit_modal_towt
from barid.schema import Label, Rel
from barid.stats.metrics import HOURLY, cv_rmse
from barid.stats.slices import SLICES, SliceCount, label_days, rate_by_slice
from barid.store import run, transaction

__all__ = [
    "RULE_ID",
    "TEST_FROM",
    "Anomaly",
    "DetectorConfig",
    "MeterScoring",
    "OnlineScorer",
    "PlantedFault",
    "ScoredDay",
    "Verdict",
    "anomalies_of",
    "detect",
    "drift_cards",
    "evaluate",
    "planted_faults",
    "score_meter",
    "score_series",
    "write_anomalies",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
TZ = QATAR.tz
RULE_ID = "unexplained_energy"
TEST_FROM = dt.date(2025, 4, 1)
"""First day of the test period: the design was settled on the scored days before it and frozen; the
rates to quote are the ones from this day on (see :func:`evaluate`)."""
HOURS_PER_DAY = 24
MIN_CALIBRATION = 20
"""Fewest unflagged days in the calibration window for a day to be judged at all."""
MAD_TO_SIGMA = 1.4826
VALIDATION_SHARE = 0.3
"""Share of the fit window, at its end, held out to choose among the baseline candidates."""
EPISODE_GAP_DAYS = 7
"""Raised days this close together are one episode (a weekend-only fault raises every week)."""
FAULT_GRACE_DAYS = 7
"""Days after a planted fault ends that count as neither a hit nor a false alarm: a drift alarm
takes a few days to wind down."""
MIN_MODE_DAYS = 10
"""Fewest training days an operating mode needs before its model is trusted. A mode seen on fewer
days (the first winter break) is not predicted, and its days are left unjudged rather than scored
against a guess."""
MODE_PERIODS = {"closed": 24, "break": 24}
"""Operating modes with no weekly pattern use hour-of-day bins, as in M&V."""


@dataclass(frozen=True, slots=True)
class DetectorConfig:
    """Every threshold, fixed before scoring. Nothing here is tuned on the evaluation months."""

    fit_days: int = 190
    """Initial baseline fit window, from the first day of the series."""
    calibration_days: int = 56
    """Eight weeks: the calibration window, and the refit interval of the baseline."""
    alpha: float = 0.05
    """Target miscoverage of the upper band: one judged day in twenty above it by chance."""
    gamma: float = 0.01
    """ACI step size (a default Gibbs and Candes report as working well)."""
    persistence: int = 2
    """Consecutive days above the band that raise an anomaly."""
    cusum_k: float = 1.0
    """CUSUM allowance, in standard deviations: a lasting shift of two sigma is the target. The
    textbook 0.5 and 5 are for independent residuals; daily residuals are autocorrelated, and on
    the development days they alarmed on a third of the days with no fault."""
    cusum_h: float = 8.0
    """CUSUM decision threshold, in standard deviations."""
    cusum_clip: float = 3.0
    """Largest daily step the CUSUM takes, in standard deviations, so one wild day (a meter glitch)
    cannot raise a drift alarm alone: three days at the clip are needed."""
    scale_floor: float = 0.10
    """Share of the median fitted day added to the expected energy when scoring."""
    alpha_floor: float = 0.01
    """Lowest level ACI may steer to. Without it a run of days above the band drives the level to
    zero and the band to infinity, which is how ACI keeps its coverage and exactly how it would
    learn to accept a lasting fault; at 0.01 the band is never wider than the window's maximum."""
    min_spread: float = 0.02
    """Smallest spread of the window the CUSUM standardises by, in score units: a baseline is not
    trusted to better than 2 % of a day's energy, so a flat window cannot make noise look huge."""
    max_fit_cv_rmse: float = HOURLY.cv_rmse_pct
    """A meter whose baseline misses the hourly CV(RMSE) limit of ASHRAE Guideline 14 (30 %) on its own
    fit window is not judged: a baseline that cannot say what the meter should have used cannot say
    what it should not have. Its days are reported as not judged, never as clear."""
    exclude_days: int = 28
    """How long a flagged episode is kept out of the calibration window and the refits: four weeks.
    After that the episode is taken as a new normal (a new season the model never saw, a lasting
    change in how the building runs), so the detector cannot stay latched on a baseline that no
    longer fits; a fault of this length is reported for its first four weeks."""
    materiality: float = 0.03
    """Smallest excess over the window's median that can be outside the band, in score units:
    3 % of the expected energy. A smaller excess is not worth an alarm whatever its p-value."""

    @property
    def scoring_start(self) -> int:
        """Index of the first judged day: the fit window, then one calibration window."""
        return self.fit_days + self.calibration_days

    @property
    def cusum_cap(self) -> float:
        """The CUSUM is capped a fifth above its threshold, so an alarm ends days after the drift does."""
        return 1.2 * self.cusum_h


DEFAULT_CONFIG = DetectorConfig()


# --- ACI band and CUSUM ----------------------------------------------------------------------------


def _conformal_upper(window: FloatArray, alpha: float) -> float:
    """Conformal quantile at level ``1 - alpha``; the window's maximum when it is too short to support it."""
    rank = min(math.ceil((window.size + 1) * (1.0 - alpha)), window.size)
    return float(np.sort(window)[rank - 1])


def _conformal_lower(window: FloatArray, alpha: float) -> float:
    rank = math.floor((window.size + 1) * alpha)
    return -math.inf if rank < 1 else float(np.sort(window)[min(rank, window.size) - 1])


@dataclass(frozen=True, slots=True)
class Verdict:
    """The detector's statement about one judged day, in score units."""

    upper: float
    lower: float
    p_value: float
    cusum: float
    above: bool
    by_cusum: bool
    raised: bool
    excluded: bool
    """The day is flagged and its episode is young: it enters neither the calibration window nor a refit."""


class OnlineScorer:
    """The state of ACI and CUSUM, advanced one day at a time; a verdict sees earlier days only."""

    def __init__(self, config: DetectorConfig = DEFAULT_CONFIG) -> None:
        self._config = config
        self._pool: deque[float] = deque(maxlen=config.calibration_days)
        self._groups: dict[str, deque[float]] = {}
        self._level = config.alpha
        self._cusum = 0.0
        self._run = 0
        self._episode_start: int | None = None
        self._last_flagged: int | None = None

    def _keep(self, score: float, group: str) -> None:
        self._pool.append(score)
        self._groups.setdefault(group, deque(maxlen=self._config.calibration_days)).append(score)

    def seed(self, score: float, group: str = "all") -> None:
        """Add an out-of-sample score to the calibration windows without judging it."""
        if math.isfinite(score):
            self._keep(score, group)

    def skip(self) -> None:
        """A day that cannot be judged (missing hours, unseen mode) breaks any run above the band."""
        self._run = 0

    def judge(self, day: int, score: float, group: str = "all") -> Verdict | None:
        """Judge day number ``day`` of operating mode ``group``.

        The band and the CUSUM reference come from the last ``calibration_days`` unflagged days of
        the same mode (a Mondrian, or group-conditional, conformal window: a closed day is noisy
        and an ordinary teaching day is not, so one window for both is wrong for each). A mode
        with fewer than ``MIN_CALIBRATION`` days of its own borrows the pooled window of all
        modes. None when the score is missing or even the pool is too short to say anything.
        """
        c = self._config
        own = self._groups.get(group, ())
        window = own if len(own) >= MIN_CALIBRATION else self._pool
        if not math.isfinite(score) or len(window) < MIN_CALIBRATION:
            self.skip()
            return None
        values = np.array(window, dtype=float)
        center = float(np.median(values))
        upper = max(_conformal_upper(values, self._level), center + c.materiality)
        lower = min(_conformal_lower(values, self._level), center - c.materiality)
        above = score > upper
        spread = max(MAD_TO_SIGMA * float(np.median(np.abs(values - center))), c.min_spread)
        step = min((score - center) / spread, c.cusum_clip)
        self._cusum = min(max(0.0, self._cusum + step - c.cusum_k), c.cusum_cap)
        by_cusum = self._cusum > c.cusum_h
        self._run = self._run + 1 if above else 0
        flagged = above or by_cusum
        if flagged:
            if self._last_flagged is None or day - self._last_flagged > EPISODE_GAP_DAYS:
                self._episode_start = day
            self._last_flagged = day
        young = flagged and self._episode_start is not None and day - self._episode_start < c.exclude_days
        verdict = Verdict(
            upper=upper,
            lower=lower,
            p_value=(1.0 + float(np.sum(values >= score))) / (values.size + 1.0),
            cusum=self._cusum,
            above=above,
            by_cusum=by_cusum,
            raised=self._run >= c.persistence or by_cusum,
            excluded=young,
        )
        self._level = min(max(self._level + c.gamma * (c.alpha - float(above)), c.alpha_floor), 1.0)
        if not verdict.excluded:
            self._keep(score, group)
        return verdict


def score_series(
    scores: FloatArray, config: DetectorConfig = DEFAULT_CONFIG, groups: Sequence[str] | None = None
) -> list[Verdict | None]:
    """Verdicts for a series of daily scores from one fixed model (NaN where a day has no score).

    Days before ``fit_days`` are in the fit window and never enter the calibration window; the
    next ``calibration_days`` seed it; judging starts after them.
    """
    scorer = OnlineScorer(config)
    out: list[Verdict | None] = []
    for t, score in enumerate(scores):
        if t < config.fit_days:
            out.append(None)
        elif t < config.scoring_start:
            scorer.seed(float(score), "all" if groups is None else groups[t])
            out.append(None)
        else:
            out.append(scorer.judge(t, float(score), "all" if groups is None else groups[t]))
    return out


# --- Baseline ---------------------------------------------------------------------------------------

_CANDIDATES: tuple[tuple[str, bool, bool], ...] = (
    ("Time-of-week TOWT", False, False),
    ("Calendar-aware TOWT", True, False),
    ("Calendar-aware TOWT + humidity", True, True),
)
"""(name, operating-calendar modes, humidity covariate): the M&V candidates, in the same order."""


@dataclass(frozen=True, slots=True)
class _Hours:
    """A meter's hourly data with everything a baseline needs, aligned row for row."""

    index: pd.DatetimeIndex
    load: FloatArray
    temperature: FloatArray
    humidity: FloatArray
    modes: np.ndarray[Any, np.dtype[np.object_]]
    day: npt.NDArray[np.int64]
    """Index of each hour's local day, counted from the first day of the series."""
    days: tuple[dt.date, ...]
    """Every local day from the first to the last."""


def _hours(series: pd.DataFrame, meter: str, station: str, scenario: Mapping[str, Any]) -> _Hours:
    needed = (meter, f"{station}.OAT", f"{station}.OA_RH")
    missing = [c for c in needed if c not in series.columns]
    if missing:
        msg = f"series has no column {missing[0]!r}"
        raise KeyError(msg)
    part = series.loc[series[meter].notna(), list(needed)]
    index = pd.DatetimeIndex(part.index)
    local = index.tz_convert(TZ) if index.tz is not None else index
    local_days = local.normalize().tz_localize(None)
    calendar_days = pd.date_range(local_days.min(), local_days.max(), freq="D")
    temperature = part[f"{station}.OAT"].to_numpy(dtype=float)
    return _Hours(
        index=index,
        load=part[meter].to_numpy(dtype=float),
        temperature=temperature,
        humidity=1000.0 * np.asarray(humidity_ratio(temperature, part[f"{station}.OA_RH"]), dtype=float),
        modes=campus_modes(index, scenario),
        day=np.asarray(calendar_days.get_indexer(local_days), dtype=np.int64),
        days=tuple(d.date() for d in calendar_days.to_pydatetime()),
    )


def _fit(h: _Hours, rows: BoolArray, candidate: tuple[str, bool, bool]) -> ModalTOWTFit:
    _, calendar, humid = candidate
    mode = h.modes if calendar else np.full(h.load.size, "all", dtype=object)
    extra = h.humidity[rows, None] if humid else None
    return fit_modal_towt(
        h.index[rows],
        h.temperature[rows],
        h.load[rows],
        mode[rows],
        periods=MODE_PERIODS,
        covariates=extra,
        covariate_names=("humidity_ratio_g_per_kg",) if humid else (),
    )


def _predict(
    h: _Hours, model: ModalTOWTFit, candidate: tuple[str, bool, bool], rows: BoolArray
) -> FloatArray:
    _, calendar, humid = candidate
    mode = h.modes if calendar else np.full(h.load.size, "all", dtype=object)
    extra = h.humidity[rows, None] if humid else None
    return model.predict(h.index[rows], h.temperature[rows], mode[rows], extra)


def _select(h: _Hours, fit_days: int) -> tuple[tuple[str, bool, bool], float]:
    """Pick the candidate by forward validation inside the fit window; return it and its in-sample CV(RMSE).

    Each candidate is fitted on the first part of the window and scored on the last
    ``VALIDATION_SHARE`` of it (nothing was fitted to those residuals, so ``n_params`` is 0).
    """
    inside = h.day < fit_days
    split = round(fit_days * (1.0 - VALIDATION_SHARE))
    train, valid = h.day < split, inside & (h.day >= split)
    errors = [
        cv_rmse(h.load[valid], _predict(h, _fit(h, train, c), c, valid), n_params=0) for c in _CANDIDATES
    ]
    best = _CANDIDATES[int(np.argmin(errors))]
    model = _fit(h, inside, best)
    fitted = _predict(h, model, best, inside)
    return best, cv_rmse(h.load[inside], fitted, n_params=model.n_params)


def _daily(h: _Hours, values: FloatArray, rows: BoolArray) -> FloatArray:
    """Sum hourly values to local days over ``rows``; NaN for a day without all 24 hours."""
    total = np.bincount(h.day[rows], weights=values[rows], minlength=len(h.days))
    count = np.bincount(h.day[rows], minlength=len(h.days))
    return np.where(count == HOURS_PER_DAY, total, np.nan)


# --- A meter's daily verdicts -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ScoredDay:
    """What the detector said about one judged day, in the meter's own unit."""

    day: dt.date
    actual: float
    expected: float
    verdict: Verdict
    scale: float
    """The day's expected energy plus the scale floor: a score times this is a residual."""


@dataclass(frozen=True, slots=True)
class MeterScoring:
    """A meter's judged days with the baseline, windows and conversion behind them."""

    meter: str
    kind: MeterKind
    baseline: str
    baseline_cv_rmse: float
    """Hourly CV(RMSE) of the first baseline on its fit window, percent (n - p)."""
    fit_end: dt.date
    """First day not in the first fit window."""
    refits: tuple[dt.date, ...]
    """First day each model was used on: the fit window's end, then every refit."""
    scoring_start: dt.date
    days: tuple[ScoredDay, ...]
    unscored_days: int
    """Days from the scoring start that could not be judged (missing hours, an unseen mode)."""
    elec_per_unit: float
    """kWh of plant electricity per kWh the meter reads (1 for an electricity meter)."""
    simulated: bool = True
    judged: bool = True
    """False when the baseline fails ``DetectorConfig.max_fit_cv_rmse``: no day of the meter was judged."""


def score_meter(
    series: pd.DataFrame,
    meter: str,
    kind: MeterKind | str,
    *,
    scenario: Mapping[str, Any],
    station: str,
    config: DetectorConfig = DEFAULT_CONFIG,
    simulated: bool = True,
) -> MeterScoring:
    """Run the whole detector over one meter: baseline, daily residuals, band, drift, persistence."""
    kind = MeterKind(kind)
    h = _hours(series, meter, station, scenario)
    n_days = len(h.days)
    if n_days <= config.scoring_start:
        msg = f"{meter}: {n_days} days is not enough for a {config.scoring_start}-day fit and calibration"
        raise ValueError(msg)
    candidate, fit_cv = _select(h, config.fit_days)
    day_mode = pd.Series(h.modes).groupby(h.day).first().reindex(range(n_days))
    scorer = OnlineScorer(config)
    flagged = np.zeros(n_days, dtype=bool)
    expected = np.full(n_days, np.nan)
    actual = _daily(h, h.load, np.ones(h.load.size, dtype=bool))
    verdicts: list[Verdict | None] = [None] * n_days
    refits: list[dt.date] = []
    scale_floor = 0.0
    trusted = fit_cv <= config.max_fit_cv_rmse
    for start in range(config.fit_days, n_days if trusted else config.fit_days, config.calibration_days):
        stop = min(start + config.calibration_days, n_days)
        trainable = (h.day < start) & ~flagged[h.day]
        model = _fit(h, trainable, candidate)
        segment = (h.day >= start) & (h.day < stop)
        predicted = np.full(h.load.size, np.nan)
        predicted[segment] = _predict(h, model, candidate, segment)
        expected[start:stop] = _daily(h, predicted, segment)[start:stop]
        if candidate[1]:
            trained_days = np.unique(h.day[trainable])
            seen = day_mode.iloc[trained_days].value_counts()
            untrusted = ~day_mode.iloc[start:stop].map(seen).fillna(0).ge(MIN_MODE_DAYS).to_numpy()
            expected[start:stop] = np.where(untrusted, np.nan, expected[start:stop])
        refits.append(h.days[start])
        if start == config.fit_days:
            fitted = np.full(h.load.size, np.nan)
            in_fit = h.day < start
            fitted[in_fit] = _predict(h, model, candidate, in_fit)
            scale_floor = config.scale_floor * float(np.nanmedian(_daily(h, fitted, in_fit)[:start]))
        for t in range(start, stop):
            score = (actual[t] - expected[t]) / (expected[t] + scale_floor)
            if t < config.scoring_start:
                scorer.seed(float(score), str(day_mode.iloc[t]))
                continue
            verdict = scorer.judge(t, float(score), str(day_mode.iloc[t]))
            verdicts[t] = verdict
            flagged[t] = verdict is not None and verdict.excluded
    judged = [
        ScoredDay(h.days[t], float(actual[t]), float(expected[t]), v, float(expected[t] + scale_floor))
        for t, v in enumerate(verdicts)
        if v is not None
    ]
    return MeterScoring(
        meter=meter,
        kind=kind,
        baseline=candidate[0],
        baseline_cv_rmse=fit_cv,
        fit_end=h.days[config.fit_days],
        refits=tuple(refits),
        scoring_start=h.days[config.scoring_start],
        days=tuple(judged),
        unscored_days=n_days - config.scoring_start - len(judged),
        elec_per_unit=impact(1.0, kind).kwh_elec_per_kwh,
        simulated=simulated,
        judged=trusted,
    )


def detect(
    series: pd.DataFrame,
    meters: Mapping[str, tuple[str, bool]],
    *,
    scenario: Mapping[str, Any],
    station: str,
    config: DetectorConfig = DEFAULT_CONFIG,
) -> list[MeterScoring]:
    """Score every meter (id to its kind and ``simulated`` flag), in id order."""
    return [
        score_meter(series, m, kind, scenario=scenario, station=station, config=config, simulated=sim)
        for m, (kind, sim) in sorted(meters.items())
    ]


# --- Anomalies --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Anomaly:
    """One raised day, in the terms of the ``Anomaly`` node."""

    meter: str
    day: dt.date
    residual_kwh: float
    """Excess over the baseline, kWh of electricity."""
    residual_native: float
    native_unit: str
    expected_kwh: float
    band_lo: float
    band_hi: float
    """Edges of the conformal band on the residual, kWh of electricity; above ``band_hi`` is outside."""
    cusum: float
    confidence: float
    """One minus the conformal p-value of the day's score against the calibration window."""
    raised_by: str
    """``band``, ``cusum`` or ``both``."""
    status: str
    simulated: bool

    @property
    def id(self) -> str:
        return f"A-{self.meter}-{self.day.isoformat()}"


def anomalies_of(scoring: MeterScoring) -> list[Anomaly]:
    """The raised days of a meter as anomalies, sized in kWh of electricity.

    An anomaly is ``open`` when its meter was still being flagged in the last
    ``EPISODE_GAP_DAYS`` days judged, ``closed`` otherwise.
    """
    if not scoring.days:
        return []
    f = scoring.elec_per_unit
    horizon = scoring.days[-1].day - dt.timedelta(days=EPISODE_GAP_DAYS)
    recent = any(d.verdict.raised for d in scoring.days if d.day > horizon)
    last_raised = max((d.day for d in scoring.days if d.verdict.raised), default=None)
    out: list[Anomaly] = []
    for d in scoring.days:
        v = d.verdict
        if not v.raised:
            continue
        out.append(
            Anomaly(
                meter=scoring.meter,
                day=d.day,
                residual_kwh=round(f * (d.actual - d.expected), 1),
                residual_native=round(d.actual - d.expected, 1),
                native_unit=meter_unit(scoring.kind),
                expected_kwh=round(f * d.expected, 1),
                band_lo=round(f * v.lower * d.scale, 1),
                band_hi=round(f * v.upper * d.scale, 1),
                cusum=round(v.cusum, 2),
                confidence=round(1.0 - v.p_value, 4),
                raised_by="both" if v.above and v.by_cusum else "cusum" if v.by_cusum else "band",
                status="open" if recent and d.day == last_raised else "closed",
                simulated=scoring.simulated,
            )
        )
    return out


# --- The graph --------------------------------------------------------------------------------------

_DELETE_PREVIOUS = f"MATCH (a:`{Label.ANOMALY}` {{rule_id: $rule}}) DETACH DELETE a"

_MERGE = f"""
UNWIND $rows AS r
MATCH (m:`{Label.METER}` {{id: r.meter}})
MERGE (a:`{Label.ANOMALY}` {{id: r.id}})
SET a:`{Label.FINDING}`, a += r.props
MERGE (a)-[:`{Rel.ON_METER}`]->(m)
"""


def _node(a: Anomaly) -> dict[str, Any]:
    return {
        "id": a.id,
        "meter": a.meter,
        "props": {
            "day": a.day,
            "residual_kwh": a.residual_kwh,
            "status": a.status,
            "band_lo": a.band_lo,
            "band_hi": a.band_hi,
            "cusum": a.cusum,
            "residual_native": a.residual_native,
            "native_unit": a.native_unit,
            "expected_kwh": a.expected_kwh,
            "confidence": a.confidence,
            "raised_by": a.raised_by,
            "rule_id": RULE_ID,
            "simulated": a.simulated,
        },
    }


def write_anomalies(db: relate.Connection, anomalies: Iterable[Anomaly]) -> int:
    """Replace the store's unexplained-energy anomalies with ``anomalies``, in one transaction.

    The ids are deterministic (``A-<meter>-<day>``), so running it twice leaves the same graph.
    Returns how many anomalies the store holds afterwards.
    """
    rows = [_node(a) for a in anomalies]
    with transaction(db):
        db.execute(_DELETE_PREVIOUS, {"rule": RULE_ID}).consume()
        for start in range(0, len(rows), 500):
            db.execute(_MERGE, {"rows": rows[start : start + 500]}).consume()
    return len(rows)


# --- The residual-drift card ------------------------------------------------------------------------


def _episodes(days: Sequence[dt.date]) -> list[tuple[int, int]]:
    """Index ranges ``[first, last]`` of sorted days that are no more than ``EPISODE_GAP_DAYS`` apart."""
    out: list[tuple[int, int]] = []
    first = 0
    for i in range(1, len(days) + 1):
        if i == len(days) or (days[i] - days[i - 1]).days > EPISODE_GAP_DAYS:
            out.append((first, i - 1))
            first = i
    return out


def drift_cards(
    db: relate.Connection,
    catalogue: Catalog,
    *,
    meter: str | None = None,
    since: dt.date | None = None,
    until: dt.date | None = None,
    limit: int = 20,
    trace_limit: int = 12,
) -> list[dict[str, Any]]:
    """The facts a residual-drift card needs, one card per episode, largest excess first.

    A card is data: the meter and its kind, the period, the excess in kWh of electricity (and in
    the meter's own unit), the expected energy over the same days, how far above the baseline that
    is, the typical band, how sure the detector is, and the trace down the meter's subtree (units
    and rooms, open faults first). It is read through the catalogue (``mv_anomalies`` and
    ``agent_meter_subtree``), so a card shows what a user querying the store would see; a package
    that draws it needs only this shape.
    """
    rows = run(
        db,
        catalogue.get("mv_anomalies"),
        {
            "meter": meter,
            "since": None if since is None else since.isoformat(),
            "until": None if until is None else until.isoformat(),
            "limit": 10_000,
        },
    )
    by_meter: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: (r["meter"], r["day"])):
        by_meter.setdefault(str(row["meter"]), []).append(dict(row))
    cards: list[dict[str, Any]] = []
    for meter_id, items in by_meter.items():
        trace = [
            dict(r)
            for r in run(db, catalogue.get("agent_meter_subtree"), {"meter": meter_id, "limit": trace_limit})
        ]
        days = [i["day"] for i in items]
        for first, last in _episodes(days):
            part = items[first : last + 1]
            excess = sum(float(i["residual_kwh"]) for i in part)
            expected = sum(float(i["expected_kwh"]) for i in part)
            cards.append(
                {
                    "kind": "residual_drift",
                    "meter": meter_id,
                    "meter_kind": part[0]["meter_kind"],
                    "native_unit": part[0]["native_unit"],
                    "simulated": bool(part[0]["simulated"]),
                    "period": {"start": days[first].isoformat(), "end": days[last].isoformat()},
                    "days_flagged": len(part),
                    "excess_kwh_elec": round(excess, 1),
                    "excess_native": round(sum(float(i["residual_native"]) for i in part), 1),
                    "expected_kwh_elec": round(expected, 1),
                    "excess_pct": None if expected <= 0 else round(100.0 * excess / expected, 1),
                    "band_kwh_elec": {
                        "lo_median": float(np.median([i["band_lo"] for i in part])),
                        "hi_median": float(np.median([i["band_hi"] for i in part])),
                    },
                    "confidence": {
                        "min": min(float(i["confidence"]) for i in part),
                        "median": float(np.median([i["confidence"] for i in part])),
                    },
                    "raised_by": sorted({str(i["raised_by"]) for i in part}),
                    "status": "open" if any(i["status"] == "open" for i in part) else "closed",
                    "trace": trace,
                }
            )
    cards.sort(key=lambda c: (-c["excess_kwh_elec"], c["meter"], c["period"]["start"]))
    return cards[:limit]


# --- Evaluation on planted faults -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlantedFault:
    """A fault the twin planted: the days it was active and the meters it can show on."""

    id: str
    kind: str
    start: dt.date
    end: dt.date
    meters: tuple[str, ...]
    impact: Mapping[str, float] = field(default_factory=dict[str, float])
    """The twin's noise-free effect (``chw_kwh_th`` and ``building_elec_kwh``) over the window."""


def planted_faults(
    truth: Mapping[str, Any], building_meters: Mapping[str, Sequence[str]]
) -> list[PlantedFault]:
    """The scenarios of a ground-truth report; a scenario with no listed meters gets its building's."""
    out: list[PlantedFault] = []
    for s in truth.get("scenarios", []):
        listed = tuple(str(m) for m in s.get("entities", {}).get("meters", ()))
        meters = listed or tuple(building_meters.get(str(s.get("building", "")), ()))
        out.append(
            PlantedFault(
                id=str(s["id"]),
                kind=str(s["kind"]),
                start=dt.date.fromisoformat(str(s["start"])),
                end=dt.date.fromisoformat(str(s["end"])),
                meters=meters,
                impact={k: float(v) for k, v in s.get("impact", {}).items()},
            )
        )
    return out


def _rate(count: SliceCount) -> dict[str, Any]:
    return {
        "days": count.days,
        "events": count.events,
        "rate": None if count.rate is None else round(count.rate, 4),
    }


def _within(day: dt.date, fault: PlantedFault, grace: int = 0) -> bool:
    return fault.start <= day <= fault.end + dt.timedelta(days=grace)


def _meter_fault_row(s: MeterScoring, fault: PlantedFault) -> dict[str, Any]:
    window = [d for d in s.days if _within(d.day, fault)]
    raised = [d for d in window if d.verdict.raised]
    f = s.elec_per_unit
    key = "chw_kwh_th" if s.kind is MeterKind.CHILLED_WATER else "building_elec_kwh"
    true_native = fault.impact.get(key)
    measured = sum(d.actual - d.expected for d in window)
    first = raised[0].day if raised else None
    return {
        "fault": fault.id,
        "kind": fault.kind,
        "meter": s.meter,
        "window": [fault.start.isoformat(), fault.end.isoformat()],
        "learned_by_baseline": fault.start < s.fit_end,
        "judged_days": len(window),
        "raised_days": len(raised),
        "detected": bool(raised),
        "first_raised": None if first is None else first.isoformat(),
        "delay_days": None if first is None else (first - fault.start).days,
        "excess_kwh_elec": round(f * measured, 1),
        "true_effect_native": true_native,
        "measured_native": round(measured, 1),
        "native_unit": meter_unit(s.kind),
    }


def _by_month(days: Sequence[dt.date]) -> dict[tuple[int, int], list[dt.date]]:
    out: dict[tuple[int, int], list[dt.date]] = {}
    for day in days:
        out.setdefault((day.year, day.month), []).append(day)
    return out


def _episode_count(days: Sequence[dt.date], raised: Sequence[bool]) -> int:
    count, last = 0, None
    for day, hit in zip(days, raised, strict=True):
        if hit:
            count += last is None or (day - last).days > EPISODE_GAP_DAYS
            last = day
    return count


def _block(
    scorings: Sequence[MeterScoring],
    faults: Sequence[PlantedFault],
    first: dt.date,
    last: dt.date,
    labels_for: Mapping[str, Any],
) -> dict[str, Any]:
    """Detection and false alarms over the days ``first`` to ``last``."""
    by_meter = {s.meter: s for s in scorings}
    inside = [f for f in faults if first <= f.start <= last]
    rows = [_meter_fault_row(by_meter[m], f) for f in inside for m in f.meters if m in by_meter]
    headline = [r for r in rows if not r["learned_by_baseline"] and r["judged_days"] > 0]
    not_judged = [f"{r['fault']} on {r['meter']}" for r in rows if r["judged_days"] == 0]
    detected = [r for r in headline if r["detected"]]
    delays = sorted(r["delay_days"] for r in detected if r["delay_days"] is not None)
    tp = fp = clean_days = alarm_days = episodes = months = months_with_alarm = 0
    totals = {name: SliceCount(0, 0) for name in ("all", *map(str, SLICES))}
    for s in scorings:
        mine = [f for f in faults if s.meter in f.meters]
        days = [d.day for d in s.days if first <= d.day <= last]
        if not days:
            continue
        raised = {d.day: d.verdict.raised for d in s.days}
        for d in days:
            if raised[d]:
                if any(_within(d, f) for f in mine if f.start >= s.fit_end):
                    tp += 1
                elif not any(_within(d, f, FAULT_GRACE_DAYS) for f in mine):
                    fp += 1
        for (year, month), month_days in _by_month(days).items():
            start = dt.date(year, month, 1)
            end = dt.date(year, month, calendar.monthrange(year, month)[1])
            whole = start >= max(first, s.scoring_start) and end <= last
            touched = any(
                start <= f.end + dt.timedelta(days=FAULT_GRACE_DAYS) and end >= f.start for f in mine
            )
            if not whole or touched or len(month_days) < 0.9 * ((end - start).days + 1):
                continue
            flags = [raised[d] for d in month_days]
            months += 1
            months_with_alarm += any(flags)
            clean_days += len(flags)
            alarm_days += sum(flags)
            episodes += _episode_count(list(month_days), flags)
            labels = label_days(month_days, **labels_for)
            counts = rate_by_slice(labels, pd.Series(flags, index=labels.index))
            for name, c in counts.items():
                totals[name] = SliceCount(totals[name].days + c.days, totals[name].events + c.events)
    return {
        "from": first.isoformat(),
        "to": last.isoformat(),
        "planted_faults": len(headline),
        "not_judged": not_judged,
        "detected": len(detected),
        "detection_rate": None if not headline else round(len(detected) / len(headline), 3),
        "median_delay_days": None if not delays else float(np.median(delays)),
        "day_precision": None if tp + fp == 0 else round(tp / (tp + fp), 3),
        "day_precision_counts": {"raised_in_window": tp, "raised_outside_windows": fp},
        "faults": rows,
        "fault_free": {
            "meter_months": months,
            "meter_months_with_alarm": months_with_alarm,
            "share_of_months_with_alarm": None if not months else round(months_with_alarm / months, 3),
            "judged_meter_days": clean_days,
            "raised_meter_days": alarm_days,
            "false_alarm_rate_per_day": None if not clean_days else round(alarm_days / clean_days, 4),
            "false_alarm_episodes": episodes,
            "by_slice": {name: _rate(c) for name, c in totals.items()},
        },
    }


def evaluate(
    scorings: Sequence[MeterScoring],
    faults: Sequence[PlantedFault],
    *,
    test_from: dt.date,
    ramadan: Iterable[dt.date] = (),
    holidays: Iterable[dt.date] = (),
) -> dict[str, Any]:
    """Detection and false-alarm rates against the planted faults, by slice, on two periods.

    The design was settled looking at the *development* period only (the scored days before
    ``test_from``); the *test* period (from ``test_from`` on) was not looked at until the design
    was frozen, and is the one to quote. Each block reports:

    * **Detection** per planted fault and meter whose window starts in the block: whether any day
      of the window was raised, the delay in days, how many judged days were raised, and the
      measured excess against the twin's own figure. A fault that began inside the baseline's
      fit window is listed but kept out of the headline: the baseline learned it as normal.
    * **False alarms** over fault-free meter-months: whole months in the block in which no planted
      fault (plus ``FAULT_GRACE_DAYS``) touches the meter. Per judged meter-day, per episode, as
      the share of months with any alarm, and per slice (``barid.stats.slices``).
    """
    labels_for = {"ramadan": set(ramadan), "holidays": set(holidays)}
    start = min((s.scoring_start for s in scorings), default=test_from)
    end = max((s.days[-1].day for s in scorings if s.days), default=test_from)
    return {
        "development": _block(scorings, faults, start, test_from - dt.timedelta(days=1), labels_for),
        "test": _block(scorings, faults, test_from, end, labels_for),
    }
