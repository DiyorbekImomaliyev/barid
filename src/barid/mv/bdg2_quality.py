"""How good is a TOWT baseline on real chilled-water meters? A check on BDG2.

Before trusting TOWT to verify a planted saving on the simulated campus, it should earn
that trust on metered buildings. Every usable BDG2 chilled-water meter gets a TOWT fitted
to 2016 with its own site's weather, and is scored twice against the Guideline 14 hourly
limits (CV(RMSE) <= 30 %, |NMBE| <= 10 %):

* in-sample on 2016 with ``n - p``: the baseline-fitness test Guideline 14 defines;
* out-of-sample on 2017 with ``p = 0``: whether the baseline still describes the building a
  year later, which is what an M&V reporting period actually asks of it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from barid.federated.bdg2 import PROVENANCE, TEST_YEAR, TRAIN_YEAR, Bdg2
from barid.mv.towt import fit_towt
from barid.stats.metrics import HOURLY, FitMetrics, fit_metrics

__all__ = ["HOT_SITES", "MeterQuality", "assess_meters", "markdown", "summarise"]


@dataclass(frozen=True, slots=True)
class MeterQuality:
    meter: str
    site: str
    n_params: int
    fit: FitMetrics
    test: FitMetrics

    def row(self) -> dict[str, object]:
        out: dict[str, object] = {"meter": self.meter, "site": self.site, "n_params": self.n_params}
        out.update({f"fit_{k}": v for k, v in asdict(self.fit).items() if k != "n_params"})
        out.update({f"test_{k}": v for k, v in asdict(self.test).items() if k != "n_params"})
        out["fit_meets_g14"] = self.fit.meets(HOURLY)
        out["test_meets_g14"] = self.test.meets(HOURLY)
        return out


def assess_meters(data: Bdg2, meters: Iterable[str]) -> list[MeterQuality]:
    """Fit and score TOWT for each meter. Meters TOWT cannot fit are skipped, not hidden:
    the caller compares the result count with the input count."""
    results: list[MeterQuality] = []
    chw = data.chilled_water
    weather = {site: data.site_weather(site) for site in data.sites(meters)}
    for meter in meters:
        site = meter.split("_", 1)[0]
        frame = pd.DataFrame({"load": chw[meter], "temperature": weather[site]["temperature_c"]})
        train, test = frame.loc[str(TRAIN_YEAR)], frame.loc[str(TEST_YEAR)]
        try:
            model = fit_towt(pd.DatetimeIndex(train.index), train["temperature"], train["load"])
        except ValueError:
            continue
        fit_pred = model.predict(pd.DatetimeIndex(train.index), train["temperature"])
        test_pred = model.predict(pd.DatetimeIndex(test.index), test["temperature"])
        results.append(
            MeterQuality(
                meter=meter,
                site=site,
                n_params=model.n_params,
                fit=fit_metrics(train["load"], fit_pred, n_params=model.n_params),
                test=fit_metrics(test["load"], test_pred, n_params=0),
            )
        )
    return results


HOT_SITES = ("Fox", "Bull", "Panther")
"""The hot-climate sites that form the core of the federation (data card, section 10)."""


def _column(rows: pd.DataFrame, name: str) -> np.ndarray[Any, np.dtype[np.float64]]:
    return rows[name].to_numpy(dtype=float)


def _group_summary(rows: pd.DataFrame) -> dict[str, float | int]:
    fit_ok, test_ok = _column(rows, "fit_meets_g14"), _column(rows, "test_meets_g14")
    return {
        "meters": len(rows),
        "fit_meets_g14": int(fit_ok.sum()),
        "fit_meets_g14_pct": round(100.0 * float(fit_ok.mean()), 1),
        "test_meets_g14": int(test_ok.sum()),
        "test_meets_g14_pct": round(100.0 * float(test_ok.mean()), 1),
        "fit_cv_rmse_median": round(float(np.nanmedian(_column(rows, "fit_cv_rmse_pct"))), 1),
        "test_cv_rmse_median": round(float(np.nanmedian(_column(rows, "test_cv_rmse_pct"))), 1),
        "test_abs_nmbe_median": round(float(np.nanmedian(np.abs(_column(rows, "test_nmbe_pct")))), 1),
    }


def _failure_causes(rows: pd.DataFrame) -> dict[str, int]:
    """Why out-of-sample checks fail: scatter (CV(RMSE)), bias (NMBE) or both."""
    failed = _column(rows, "test_meets_g14") == 0
    scatter = ~(_column(rows, "test_cv_rmse_pct") <= HOURLY.cv_rmse_pct) & failed
    bias = ~(np.abs(_column(rows, "test_nmbe_pct")) <= HOURLY.nmbe_pct) & failed
    return {
        "failed": int(failed.sum()),
        "cv_rmse_only": int((scatter & ~bias).sum()),
        "nmbe_only": int((bias & ~scatter).sum()),
        "both": int((scatter & bias).sum()),
    }


def _finite(record: dict[Any, Any]) -> dict[str, Any]:
    """JSON has no NaN: undefined metrics (e.g. a zero-mean test year) become null."""
    return {
        str(k): None
        if isinstance(v, float) and not np.isfinite(v)
        else v.item()
        if isinstance(v, np.generic)
        else v
        for k, v in record.items()
    }


def summarise(results: list[MeterQuality], meters_considered: int) -> dict[str, Any]:
    """Counts by site and overall, plus the per-meter table."""
    rows = pd.DataFrame([r.row() for r in results])
    fit_cv = rows["fit_cv_rmse_pct"].to_numpy(dtype=float)
    return {
        "method": (
            "TOWT (LBNL), fitted on 2016 with each site's own weather and predictions floored at zero; "
            "ASHRAE Guideline 14 hourly limits"
        ),
        "data": {"source": PROVENANCE.source, "licence": PROVENANCE.licence},
        "thresholds": {"cv_rmse_pct": HOURLY.cv_rmse_pct, "abs_nmbe_pct": HOURLY.nmbe_pct},
        "dof_convention": (
            "in-sample (2016): n - p with p = rank of the TOWT design; out-of-sample (2017): p = 0"
        ),
        "selection": "BDG2 cleaned chilled-water meters with <= 20 % missing hours and a positive 2016 mean",
        "meters_considered": meters_considered,
        "meters_fitted": len(results),
        "overall": _group_summary(rows),
        "hot_sites": _group_summary(rows.loc[rows["site"].isin(HOT_SITES).to_numpy()]),
        "by_site": {str(site): _group_summary(group) for site, group in rows.groupby("site")},
        "test_failure_causes": _failure_causes(rows),
        "fit_cv_rmse_quartiles": [round(float(q), 1) for q in np.nanpercentile(fit_cv, [25, 50, 75])],
        "meters": [_finite(r) for r in rows.round(4).to_dict(orient="records")],
    }


def markdown(summary: dict[str, Any]) -> str:
    overall, hot, causes = summary["overall"], summary["hot_sites"], summary["test_failure_causes"]
    lines = [
        "# TOWT baseline quality on BDG2 chilled-water meters",
        "",
        f"Generated by `barid mv bdg2-quality`. {summary['selection']}: "
        f"{summary['meters_fitted']} of {summary['meters_considered']} meters fitted.",
        "",
        "TOWT (LBNL time-of-week-and-temperature) is fitted to 2016 with each site's own weather and scored "
        "against the ASHRAE Guideline 14 hourly limits (CV(RMSE) <= 30 %, |NMBE| <= 10 %): in-sample on 2016 "
        "(n - p, the Guideline 14 baseline test) and out-of-sample on 2017 (p = 0, what a reporting period "
        "asks of a baseline). As on the campus, predictions are floored at zero, with the coefficients "
        "fitted by least squares on the floored predictions (see `barid.mv.towt`).",
        "",
        f"Data: {summary['data']['source']} Licence: {summary['data']['licence']}.",
        "",
        f"**{overall['fit_meets_g14']} of {overall['meters']} meters "
        f"({overall['fit_meets_g14_pct']} %) pass in-sample; {overall['test_meets_g14']} "
        f"({overall['test_meets_g14_pct']} %) pass on the following year.** "
        f"At the three hot sites (Fox, Bull, Panther) the figures are {hot['fit_meets_g14']} of "
        f"{hot['meters']} ({hot['fit_meets_g14_pct']} %) and {hot['test_meets_g14']} "
        f"({hot['test_meets_g14_pct']} %).",
        "",
        "| Site | Meters | Meets G14 in-sample (2016) | Meets G14 out-of-sample (2017) "
        "| Median CV(RMSE) 2016 | Median CV(RMSE) 2017 | Median abs NMBE 2017 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    lines += [_md_row(site, stats) for site, stats in sorted(summary["by_site"].items())]
    lines += [_md_row("Hot sites", hot), _md_row("**All**", overall)]
    with_scatter = causes["cv_rmse_only"] + causes["both"]
    lines += [
        "",
        f"Of the {causes['failed']} out-of-sample failures, {causes['cv_rmse_only']} fail on CV(RMSE) alone, "
        f"{causes['nmbe_only']} on NMBE alone and {causes['both']} on both"
        + (
            f": {with_scatter} involve hour-to-hour scatter that a schedule-and-temperature model cannot "
            f"explain, and a shift in the annual level on its own explains only {causes['nmbe_only']}."
            if with_scatter > causes["failed"] / 2
            else "."
        ),
        "A baseline is therefore checked against these limits before any saving is reported from it, "
        "rather than assumed fit.",
    ]
    return "\n".join(lines) + "\n"


def _md_row(name: str, stats: dict[str, Any]) -> str:
    return (
        f"| {name} | {stats['meters']} | {stats['fit_meets_g14']} ({stats['fit_meets_g14_pct']} %) "
        f"| {stats['test_meets_g14']} ({stats['test_meets_g14_pct']} %) | {stats['fit_cv_rmse_median']} % "
        f"| {stats['test_cv_rmse_median']} % | {stats['test_abs_nmbe_median']} % |"
    )
