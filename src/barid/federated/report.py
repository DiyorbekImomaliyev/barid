"""``reports/fl/``: results JSON, the Markdown write-up and the SVG charts.

Aggregation convention, used everywhere: a client's score is the **median over its meters**
of the per-meter metric; a method's score for one seed is the **mean over clients** (each
client counts once, however many meters it has); the reported figure is the mean and
standard deviation of that over seeds. Guideline 14 pass rates are pooled over meters.
Seeds vary initialisation, sampling and boosting only; the test year is fixed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from itertools import pairwise
from typing import Any

import numpy as np

from barid.data.bdg2 import PROVENANCE, unit_of
from barid.data.bdg2 import client as spec_of
from barid.federated.dataset import HOUR_FEATURES, METER_FEATURES, ClientData
from barid.federated.dm import diebold_mariano
from barid.federated.evaluation import ClientScore, naive_predictions, score_predictions
from barid.federated.experiment import (
    COLD_START_METHODS,
    METHODS,
    ExperimentConfig,
    Outcome,
    raw_upload_bytes,
)
from barid.federated.signature import SIGNATURE_FEATURES
from barid.stats.svg import SERIES, Svg, fmt, nice_ticks

__all__ = ["charts", "results", "results_markdown"]

DM_HORIZON = 7
"""Newey-West lags (h - 1 = 6) for daily losses: a week of weather persistence."""

LEAVES = {
    "local_mlp": "nothing",
    "local_lgbm": "nothing",
    "central_mlp": "every raw reading",
    "central_lgbm": "every raw reading",
    "fedavg": "a masked update (the server sees only the sum), sample count",
    "fedprox": "a masked update (the server sees only the sum), sample count",
    "clustered_fedavg": "a masked update (the server sees only the sum), sample count, signature",
    "fedavg_ft": "a masked update (the server sees only the sum), sample count",
    "clustered_ft": "a masked update (the server sees only the sum), sample count, signature",
    "naive_week": "nothing (reads the building's own past load)",
    "naive_day": "nothing (reads the building's own past load)",
}
NAIVE = {"naive_week": 168, "naive_day": 24}
"""Seasonal naive forecasts and their lag in hours: no training, and no seed to vary."""
LABELS = {
    "local_mlp": "Local MLP",
    "local_lgbm": "Local LightGBM",
    "central_mlp": "Pooled MLP",
    "central_lgbm": "Pooled LightGBM",
    "fedavg": "FedAvg",
    "fedprox": "FedProx",
    "clustered_fedavg": "Clustered FedAvg",
    "fedavg_ft": "FedAvg + fine-tune",
    "clustered_ft": "Clustered FedAvg + fine-tune",
    "clustered_by_signature": "Nearest cluster by signature",
    "naive_week": "Naive: same hour a week earlier",
    "naive_day": "Naive: same hour the day before",
}
FAMILY = {  # where the training data has to go: the colour of each method in the charts
    "naive_week": "muted",
    "naive_day": "muted",
    "local_mlp": "s1",
    "local_lgbm": "s1",
    "central_mlp": "s3",
    "central_lgbm": "s3",
}
TEMPORAL_PAIRS = (
    ("fedavg", "central_mlp"),
    ("clustered_fedavg", "fedavg"),
    ("clustered_fedavg", "central_mlp"),
    ("clustered_ft", "local_mlp"),
    ("local_lgbm", "clustered_ft"),
)
COLD_PAIRS = (("clustered_by_signature", "fedavg"), ("clustered_by_signature", "central_mlp"))


def _stats(values: Sequence[float]) -> dict[str, float]:
    array = np.asarray(values, dtype=float)
    return {
        "mean": round(float(array.mean()), 2),
        "sd": round(float(array.std(ddof=1)) if array.size > 1 else 0.0, 2),
    }


def _block(by_seed: Mapping[int, Mapping[str, ClientScore]], client_ids: Sequence[str]) -> dict[str, Any]:
    seeds = sorted(by_seed)
    per_seed: dict[str, list[float]] = {"cv_rmse": [], "abs_nmbe": [], "nmae": [], "g14_pass_pct": []}
    for seed in seeds:
        summaries = [by_seed[seed][c].summary() for c in client_ids]
        per_seed["cv_rmse"].append(float(np.mean([s["cv_rmse"] for s in summaries])))
        per_seed["abs_nmbe"].append(float(np.mean([abs(s["nmbe"]) for s in summaries])))
        per_seed["nmae"].append(float(np.mean([s["nmae"] for s in summaries])))
        meters = [by_seed[seed][c] for c in client_ids]
        cv = np.concatenate([m.cv_rmse for m in meters])
        nmbe = np.concatenate([m.nmbe for m in meters])
        per_seed["g14_pass_pct"].append(float(100.0 * np.mean((cv <= 30.0) & (np.abs(nmbe) <= 10.0))))
    per_client: dict[str, dict[str, float]] = {}
    for c in client_ids:
        summaries = [by_seed[seed][c].summary() for seed in seeds]
        cv = [s["cv_rmse"] for s in summaries]
        per_client[c] = {
            "cv_rmse": round(float(np.mean(cv)), 2),
            "cv_rmse_sd": round(float(np.std(cv, ddof=1)) if len(cv) > 1 else 0.0, 2),
            "nmbe": round(float(np.mean([s["nmbe"] for s in summaries])), 2),
            "nmae": round(float(np.mean([s["nmae"] for s in summaries])), 2),
            "g14_pass_pct": round(float(np.mean([s["g14_pass_pct"] for s in summaries])), 1),
        }
    return {**{k: _stats(v) for k, v in per_seed.items()}, "per_client": per_client}


def _daily_loss(by_seed: Mapping[int, Mapping[str, ClientScore]], client_id: str) -> np.ndarray[Any, Any]:
    return np.nanmean(np.vstack([by_seed[s][client_id].daily_se for s in sorted(by_seed)]), axis=0)


def _holm(p_values: Sequence[float]) -> list[float]:
    order = np.argsort(p_values)
    m = len(p_values)
    adjusted = np.empty(m)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[index]))
        adjusted[index] = running
    return [round(float(p), 6) for p in adjusted]


def _dm_family(
    pairs: Sequence[tuple[str, str]],
    scores: Mapping[str, Mapping[int, Mapping[str, ClientScore]]],
    client_ids: Sequence[str],
    split: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for a, b in pairs:
        for c in client_ids:
            result = diebold_mariano(_daily_loss(scores[a], c), _daily_loss(scores[b], c), horizon=DM_HORIZON)
            rows.append(
                {
                    "split": split,
                    "client": c,
                    "a": a,
                    "b": b,
                    "statistic": round(result.statistic, 3),
                    "p_value": round(result.p_value, 6),
                    "mean_loss_difference": round(result.mean_difference, 6),
                    "n_days": result.n,
                }
            )
    for row, adjusted in zip(rows, _holm([r["p_value"] for r in rows]), strict=True):
        row["p_holm"] = adjusted
    return rows


def _cold_scores(outcome: Outcome, client_ids: Sequence[str]) -> dict[str, dict[int, dict[str, ClientScore]]]:
    out: dict[str, dict[int, dict[str, ClientScore]]] = {}
    for method in COLD_START_METHODS:
        for c in client_ids:
            for seed, score in outcome.cold_start.get(f"{c}:{method}", {}).items():
                out.setdefault(method, {}).setdefault(seed, {})[c] = score
    return out


def _naive(clients: Sequence[ClientData]) -> dict[str, Any]:
    """Scores of the seasonal naive forecasts, and the share of the models' scored cells each covers."""
    scores: dict[str, dict[str, ClientScore]] = {}
    coverage: dict[str, dict[str, Any]] = {}
    for name, lag in NAIVE.items():
        scores[name] = {}
        covered = scored = 0
        for c in clients:
            predictions = naive_predictions(c, lag)
            scores[name][c.id] = score_predictions(c, predictions)
            cells = np.isfinite(c.test.y) & np.isfinite(c.test.hours).all(axis=1)[:, None]
            scored += int(cells.sum())
            covered += int((cells & np.isfinite(predictions)).sum())
        coverage[name] = {
            "lag_hours": lag,
            "coverage_pct": round(100.0 * covered / scored, 2) if scored else 0.0,
            "note": "share of the cells the models are scored on that have a reading at the lag",
        }
    return {"scores": scores, "coverage": coverage}


def results(clients: Sequence[ClientData], outcome: Outcome, config: ExperimentConfig) -> dict[str, Any]:
    """Everything the report shows, as JSON-ready data."""
    ids = [c.id for c in clients]
    fed = config.fed
    model_bytes = outcome.model_bytes
    temporal = {m: _block(outcome.scores[m], ids) for m in METHODS}
    naive = _naive(clients)
    for name, by_client in naive["scores"].items():
        same = {seed: by_client for seed in config.seeds}  # noqa: C420 - fromkeys loses the value type
        temporal[name] = _block(same, ids)
    cold_scores = _cold_scores(outcome, ids)
    cold = {m: _block(s, ids) for m, s in cold_scores.items() if len(s) == len(config.seeds)}
    standardiser = outcome.standardiser
    curves = {
        strategy: {
            str(rnd): round(float(np.mean([by_seed[s][rnd] for s in by_seed if rnd in by_seed[s]])), 5)
            for rnd in sorted({r for s in by_seed.values() for r in s})
        }
        for strategy, by_seed in outcome.curves.items()
    }
    return {
        "generated_by": "barid federated run",
        "data": {
            "source": PROVENANCE.source,
            "licence": PROVENANCE.licence,
            "variant": outcome.data_variant or "unrecorded",
        },
        "task": (
            "hourly chilled-water load per meter, normalised by the meter's 2016 mean; train 2016, test 2017"
        ),
        "aggregation": "client = median over its meters; method = mean over clients; mean and sd over seeds",
        "seeds": list(config.seeds),
        "clients": [
            {
                "id": c.id,
                "site": spec_of(c.id).site,
                "climate": spec_of(c.id).climate,
                "role": spec_of(c.id).role,
                "meters": len(c.meters),
                "train_samples": c.n_samples,
                "unit": unit_of(spec_of(c.id).site),
            }
            for c in clients
        ],
        "features": {"hour": list(HOUR_FEATURES), "meter": list(METER_FEATURES)},
        "config": {
            "fed": {**asdict(fed), "mlp": asdict(fed.mlp)},
            "gbm": asdict(config.gbm),
            "cold_start_gbm": asdict(config.cold_start_gbm),
            "n_clusters": config.n_clusters,
        },
        "fedprox_mu": {
            "chosen": outcome.mu,
            "validation_mse": {str(k): round(v, 5) for k, v in outcome.mu_validation.items()},
        },
        "signature_features": list(SIGNATURE_FEATURES),
        "signatures": {
            c: {
                "raw": [round(float(v), 4) for v in outcome.signatures[c]],
                "standardised": [round(float(v), 4) for v in standardiser(outcome.signatures[c])]
                if standardiser
                else [],
                "cluster": outcome.clusters[c],
            }
            for c in ids
        },
        "signature_check": getattr(outcome, "signature_check", {}),
        "naive": naive["coverage"],
        "temporal": temporal,
        "cold_start": cold,
        "cold_start_matches": {
            c: outcome.cold_start_matches[c][min(outcome.cold_start_matches[c])]
            for c in ids
            if c in outcome.cold_start_matches
        },
        "dm_tests": {
            "horizon_days": DM_HORIZON,
            "loss": "daily mean squared normalised error over the client's meters, averaged over seeds",
            "temporal": _dm_family(TEMPORAL_PAIRS, outcome.scores, ids, "temporal"),
            "cold_start": _dm_family(COLD_PAIRS, cold_scores, ids, "cold_start") if cold else [],
        },
        "communication": {
            "n_params": outcome.n_params,
            "model_bytes": model_bytes,
            "rounds": fed.rounds,
            "bytes_per_round_per_client": 2 * model_bytes,
            "bytes_per_client_total": 2 * model_bytes * fed.rounds,
            "bytes_all_clients_total": 2 * model_bytes * fed.rounds * len(clients),
            "raw_readings_bytes_total": raw_upload_bytes(clients),
            "raw_readings_note": "lower bound for centralising: the 2016 readings alone as float64",
        },
        "convergence_cv_rmse": curves,
        "convergence_seeds": sorted({seed for by_seed in outcome.curves.values() for seed in by_seed}),
    }


# ------------------------------------------------------------------------------- markdown


def _pm(stat: Mapping[str, float]) -> str:
    return f"{stat['mean']:.1f} ± {stat['sd']:.1f}"


def _kb(n: float) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.1f} kB"


SHARED = ("central_mlp", "central_lgbm", "fedavg", "fedprox", "clustered_fedavg")
"""Methods that serve one model to many clients, without per-client fine-tuning."""
ALPHA = 0.05


def _tally(tests: Sequence[Mapping[str, Any]], a: str, b: str) -> tuple[list[str], list[str], list[str]]:
    """Clients where ``a`` is significantly better, where ``b`` is, and where neither (Holm, 5 %)."""
    better_a: list[str] = []
    better_b: list[str] = []
    neither: list[str] = []
    for t in tests:
        if t["a"] != a or t["b"] != b:
            continue
        if t["p_holm"] >= ALPHA:
            neither.append(t["client"])
        elif t["statistic"] < 0:
            better_a.append(t["client"])
        else:
            better_b.append(t["client"])
    return better_a, better_b, neither


def _names(clients: Sequence[str]) -> str:
    return ", ".join(clients) if clients else "none"


def _naive_finding(summary: Mapping[str, Any], cv: Mapping[str, float]) -> list[str]:
    """How the trained methods compare with repeating a past reading, whichever way it falls."""
    t = summary["temporal"]
    if not all(name in t for name in NAIVE):
        return []
    week, day = t["naive_week"], t["naive_day"]
    beat_week = [m for m in cv if cv[m] < week["cv_rmse"]["mean"]]
    beat_day = [m for m in cv if cv[m] < day["cv_rmse"]["mean"]]
    ids = [c["id"] for c in summary["clients"]]
    best = min(cv, key=lambda m: cv[m])
    per_client = sum(
        t[best]["per_client"][c]["cv_rmse"]
        < min(week["per_client"][c]["cv_rmse"], day["per_client"][c]["cv_rmse"])
        for c in ids
    )

    def verdict(winners: Sequence[str]) -> str:
        if len(winners) == len(cv):
            return "every trained method beats it"
        if not winners:
            return "no trained method beats it"
        return (
            f"{len(winners)} of {len(cv)} trained methods beat it ({', '.join(LABELS[m] for m in winners)})"
        )

    return [
        "- **Against naive forecasts.** Repeating each meter's reading from the same hour one week earlier "
        f"gives {week['cv_rmse']['mean']:.1f} %, and {verdict(beat_week)}; the same hour the day before "
        f"gives {day['cv_rmse']['mean']:.1f} %, and {verdict(beat_day)}. The best trained method, "
        f"{LABELS[best]} ({cv[best]:.1f} %), beats both naive forecasts on {per_client} of {len(ids)} "
        "clients. The naive forecasts read the building's own load up to the day before, which the models "
        "never do (so that they can serve a building with no meter), and they cannot serve a cold start."
    ]


def _findings(summary: Mapping[str, Any]) -> list[str]:
    t = summary["temporal"]
    cv = {m: t[m]["cv_rmse"]["mean"] for m in t if m not in NAIVE}
    bias = {m: t[m]["abs_nmbe"]["mean"] for m in t}
    dm = summary["dm_tests"]["temporal"]
    n = len(summary["clients"])
    best = min(cv, key=lambda m: cv[m])
    shared = min(SHARED, key=lambda m: cv[m])
    local = min(("local_mlp", "local_lgbm"), key=lambda m: cv[m])
    lines = [
        f"- **Best overall: {LABELS[best]}** at {cv[best]:.1f} % mean client CV(RMSE)."
        + (
            f" Each client's own model beats every shared one (the best shared model, {LABELS[shared]}, is "
            "at "
            f"{cv[shared]:.1f} %): the features say what kind of building a meter is, not which building, "
            "so a "
            "shared model has to average across buildings that differ."
            if cv[local] < cv[shared]
            else ""
        ),
    ]
    gap, gap_gbm = cv["fedavg"] - cv["central_mlp"], cv["fedavg"] - cv["central_lgbm"]
    fed_wins, pool_wins, _ = _tally(dm, "fedavg", "central_mlp")
    if gap > 0:
        lines.append(
            f"- **Federation loses to pooling.** Plain FedAvg ({cv['fedavg']:.1f} %) is {gap:.1f} points "
            "worse "
            f"than the pooled MLP trained on the same budget ({cv['central_mlp']:.1f} %, itself unstable "
            "across "
            f"seeds: sd {t['central_mlp']['cv_rmse']['sd']:.1f}) and {gap_gbm:.1f} points worse than pooled "
            f"LightGBM ({cv['central_lgbm']:.1f} %). Per client, the pooled MLP is significantly better on "
            f"{len(pool_wins)} of {n} ({_names(pool_wins)}) and FedAvg on {len(fed_wins)}. FedProx "
            f"({cv['fedprox']:.1f} %) does not close the gap, and FedAvg is more biased "
            f"(abs NMBE {bias['fedavg']:.1f} % vs {bias['central_mlp']:.1f} %)."
        )
    else:
        lines.append(
            f"- FedAvg ({cv['fedavg']:.1f} %) matches or beats the pooled MLP ({cv['central_mlp']:.1f} %)."
        )
    c_wins, f_wins, _ = _tally(dm, "clustered_fedavg", "fedavg")
    cgap = cv["clustered_fedavg"] - cv["central_mlp"]
    lines.append(
        "- **Clustering by graph signature "
        f"{'narrows the gap, unevenly' if cv['clustered_fedavg'] < cv['fedavg'] else 'does not help'}.** "
        f"Clustered FedAvg reaches {cv['clustered_fedavg']:.1f} % "
        f"({cv['fedavg'] - cv['clustered_fedavg']:+.1f} "
        f"points on FedAvg; {abs(cgap):.1f} points {'worse' if cgap > 0 else 'better'} than the pooled MLP, "
        f"{abs(cv['clustered_fedavg'] - cv['central_lgbm']):.1f} points "
        f"{'worse' if cv['clustered_fedavg'] > cv['central_lgbm'] else 'better'} than pooled LightGBM) with "
        "no "
        f"raw reading leaving a client. Per client it beats FedAvg significantly on {len(c_wins)} of {n} and "
        f"loses on {len(f_wins)} ({_names(f_wins)}). The clusters come from store metadata only."
    )
    lines += _naive_finding(summary, cv)
    ft_wins, loc_wins, ties = _tally(dm, "clustered_ft", "local_mlp")
    lines.append(
        f"- **Personalisation draws level with local training, no more.** Fine-tuning the cluster model on "
        f"each client's own data gives {cv['clustered_ft']:.1f} % against the local MLP's "
        f"{cv['local_mlp']:.1f} % (significantly better on {len(ft_wins)} client(s), worse on "
        f"{len(loc_wins)}, "
        f"no difference on {len(ties)}) and still trails local LightGBM ({cv['local_lgbm']:.1f} %). It does "
        f"remove most of FedAvg's bias: abs NMBE {bias['clustered_ft']:.1f} % against "
        f"{bias['fedavg']:.1f} %."
    )
    cold = summary["cold_start"]
    if cold:
        cc = {m: cold[m]["cv_rmse"]["mean"] for m in cold}
        cb = {m: cold[m]["abs_nmbe"]["mean"] for m in cold}
        pooled = min(cc["central_mlp"], cc["central_lgbm"])
        vs_pool = (
            "on a par with the pooled models on average"
            if cc["fedavg"] <= pooled
            else f"{cc['fedavg'] - pooled:.1f} points behind the best pooled model"
        )
        sig_wins, avg_wins, _ = _tally(summary["dm_tests"]["cold_start"], "clustered_by_signature", "fedavg")
        lines.append(
            "- **Cold start** (a client with no load history, so local training is impossible): global "
            "FedAvg "
            f"gives {cc['fedavg']:.1f} %, {vs_pool} (pooled MLP {cc['central_mlp']:.1f} %, pooled LightGBM "
            f"{cc['central_lgbm']:.1f} %) without centralising any reading, though with more bias (abs NMBE "
            f"{cb['fedavg']:.1f} % vs {cb['central_mlp']:.1f} %). Serving the newcomer its nearest "
            "cluster's model "
            f"{'does not help' if cc['clustered_by_signature'] >= cc['fedavg'] else 'helps'} on average "
            f"({cc['clustered_by_signature']:.1f} %): it beats FedAvg on {len(sig_wins)} clients "
            f"({_names(sig_wins)}) and loses on {len(avg_wins)} ({_names(avg_wins)}). The signature is a "
            "coarse guide to which buildings behave alike."
        )
    return lines


def _temporal_table(summary: Mapping[str, Any]) -> list[str]:
    rows = [
        "| Method | CV(RMSE) % | abs NMBE % | NMAE % | Meters meeting G14 % | What leaves each client |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for m, block in summary["temporal"].items():
        rows.append(
            f"| {LABELS[m]} | {_pm(block['cv_rmse'])} | {_pm(block['abs_nmbe'])} | {_pm(block['nmae'])} "
            f"| {_pm(block['g14_pass_pct'])} | {LEAVES[m]} |"
        )
    return rows


def _per_client_table(blocks: Mapping[str, Any], methods: Sequence[str], ids: Sequence[str]) -> list[str]:
    header = "| Client | " + " | ".join(LABELS[m] for m in methods) + " |"
    rows = [header, "|---|" + "---:|" * len(methods)]
    for c in ids:
        cells = [f"{blocks[m]['per_client'][c]['cv_rmse']:.1f}" for m in methods]
        rows.append(f"| {c} | " + " | ".join(cells) + " |")
    return rows


def _p(value: float) -> str:
    return "< 1e-6" if value < 1e-6 else f"{value:.3g}"


def _dm_table(tests: Sequence[Mapping[str, Any]]) -> list[str]:
    rows = ["| A vs B | Client | DM (HLN) | p | p (Holm) | Lower loss |", "|---|---|---:|---:|---:|---|"]
    for t in tests:
        winner = LABELS[t["a"]] if t["statistic"] < 0 else LABELS[t["b"]]
        verdict = winner if t["p_holm"] < 0.05 else "no significant difference"
        rows.append(
            f"| {LABELS[t['a']]} vs {LABELS[t['b']]} | {t['client']} | {t['statistic']:.2f} "
            f"| {_p(t['p_value'])} | {_p(t['p_holm'])} | {verdict} |"
        )
    return rows


THREAT_MODEL = (
    "**Threat model.** *What leaves a client:* in every round, its model update after local training "
    "({n_params:,} numbers) and its mean local loss, both weighted by its share of the training samples "
    "and masked for secure aggregation, so the aggregator learns only their sums: the next global model "
    "and the federation's mean loss, never one client's update, loss or update norm (the federation store "
    "records the sum's loss and each client's sample count); at enrolment, its training-sample count, "
    "which sets its weight; once, before training, its {n_sig}-number graph signature (shares of six "
    "building-use groups, the quartiles of log floor area, cooling degree-days of the training year and the "
    "log meter count), computed by `fl_client_signature` from store metadata; and, if it chooses, aggregate "
    "test metrics. *What never leaves:* meter readings at any resolution, the typical-day profiles, "
    "building names and ids, individual floor areas, its weather series, and any feature-scaling statistics "
    "(features are scaled with fixed physical constants, so none are exchanged). *What this does not "
    "claim:* there is **no differential privacy by default**: the global model each round produces is exact, "
    "and models are known to leak information about their training data (membership inference, gradient "
    "inversion), so the federation could still learn something about one client from the sequence of "
    "models. Client-level DP-FedAvg is offered and its accuracy cost measured in [privacy.md](privacy.md). "
    "Secure aggregation is simulated in one process, with no key agreement, no dropout recovery and no "
    "client colluding with the server (privacy.md lists what a deployment adds); a cluster of one client has "
    "nobody to hide among, so its rounds run without it and the store says so. There is no defence against a "
    "malicious aggregator or poisoned updates, and secure aggregation makes a poisoned update harder to see; "
    "`fl_contamination` only traces its reach afterwards. The signature and the sample count are disclosed "
    "in the clear, and a client may consider its portfolio composition and climate sensitive."
)


def _signature_check(check: Mapping[str, Any]) -> list[str]:
    """What reading cooling degree-days from the training year alone changed in the signatures."""
    if not check:
        return []
    after, before = check["cdd18_training_year"], check["cdd18_both_years"]
    shifts = {c: after[c] - before[c] for c in after}
    largest = max(shifts, key=lambda c: abs(shifts[c]))

    def groups(key: str) -> str:
        return "; ".join(", ".join(group) for group in check[key])

    verdict = (
        f"the clusters change to {groups('clusters_training_year')} "
        f"(they were {groups('clusters_both_years')})"
        if check["clusters_changed"]
        else "every client stays in the same cluster"
    )
    return [
        "The signature's cooling degree-days (base 18 °C) are read from 2016 weather only; they once "
        "averaged 2016 and 2017, and 2017 is the test year. The largest shift is "
        f"{largest}'s, {shifts[largest]:+,.0f} degree-days a year ({before[largest]:,.0f} to "
        f"{after[largest]:,.0f}), and {verdict}.",
        "",
    ]


def _naive_note(summary: Mapping[str, Any]) -> list[str]:
    naive = summary.get("naive") or {}
    if not naive:
        return []
    covered = "; ".join(
        f"{LABELS[name].removeprefix('Naive: ')}, {n['coverage_pct']:.1f} %" for name, n in naive.items()
    )
    return [
        "The naive rows repeat a past reading of the same meter: no training, so no seed spread. A naive "
        "forecast is scored on the same test hours as the models wherever the reading it repeats exists "
        f"(share of the models' scored cells covered: {covered}).",
    ]


def results_markdown(summary: Mapping[str, Any]) -> str:
    ids = [c["id"] for c in summary["clients"]]
    comm = summary["communication"]
    seeds = summary["seeds"]
    lines = [
        "# Federated chilled-water forecasting on seven BDG2 clients",
        "",
        f"Generated by `barid federated run` ({len(seeds)} seeds: {', '.join(map(str, seeds))}). Source "
        f"data: {summary['data']['source']} Licence: {summary['data']['licence']}. These are US "
        "buildings; nothing here is Doha data, and the hot-climate sites stand in for Gulf conditions.",
        "",
        f"**Task.** {summary['task']}. Features: the site's own weather and calendar "
        f"({len(summary['features']['hour'])} hourly features) and the building's use group and floor area "
        f"({len(summary['features']['meter'])}); never past load, so a model can forecast a building it has "
        "never "
        "metered. Every MLP method gets the same budget of gradient samples; LightGBM is a reference with "
        "its "
        "own fixed settings. "
        f"**Aggregation:** {summary['aggregation']}.",
        "",
        "## Findings",
        "",
        *_findings(summary),
        "",
        "## Temporal split (train 2016, test 2017)",
        "",
        *_temporal_table(summary),
        "",
        "![Mean client CV(RMSE) by method](fl_temporal.svg)",
        "",
        "Per-client median CV(RMSE) %, mean over seeds:",
        "",
        *_per_client_table(summary["temporal"], list(summary["temporal"]), ids),
        "",
        *_naive_note(summary),
        "",
        "![Test error of the shared models by round](fl_convergence.svg)",
        "",
        _convergence_sentence(summary),
        "",
        f"FedProx's proximal weight was chosen on the last two months of 2016 (never on 2017): mu = "
        f"{summary['fedprox_mu']['chosen']:g}, from validation MSE "
        + ", ".join(f"{k}: {v}" for k, v in summary["fedprox_mu"]["validation_mse"].items())
        + ". The differences are small, and the chosen value sits at the edge of the grid.",
        "",
    ]
    cold = summary["cold_start"]
    if cold:
        methods = list(cold)
        lines += [
            "## Cold start (leave one site out)",
            "",
            "Each site in turn is held out of the federation, with both of its clients where the site is "
            "split by use (Fox, Bull), so no building at the newcomer's site, and none of its weather, "
            "trains what it receives. The remaining clients are standardised and clustered afresh; each "
            "newcomer computes its own signature, standardises it with the federation's published mean and "
            "scale, and asks the fold's federation store for its nearest member (`fl_similar_clients`, "
            "vector search). It then forecasts 2017 with that member's cluster model, having trained on "
            "nothing. Its 2016 mean is used only to express its targets on the normalised "
            "scale (as a monthly bill would); the models never see its readings.",
            "",
            "| Method | CV(RMSE) % | abs NMBE % | NMAE % |",
            "|---|---:|---:|---:|",
            *[
                f"| {LABELS[m]} | {_pm(cold[m]['cv_rmse'])} | {_pm(cold[m]['abs_nmbe'])} | "
                f"{_pm(cold[m]['nmae'])} |"
                for m in methods
            ],
            "",
            *_per_client_table(cold, methods, ids),
            "",
            "| Held-out client | Nearest member | Similarity | Cluster used |",
            "|---|---|---:|---:|",
            *[
                f"| {c} | {m['nearest']} | {m['score']:.3f} | {m['cluster']} |"
                for c, m in summary["cold_start_matches"].items()
            ],
            "",
            "![Cold-start CV(RMSE) per held-out client](fl_cold_start.svg)",
            "",
        ]
    dm = summary["dm_tests"]
    lines += [
        "## Are the differences real? Diebold-Mariano tests",
        "",
        f"Two-sided DM tests with the Harvey-Leybourne-Newbold correction on the {dm['loss']} "
        f"(Newey-West variance with {dm['horizon_days'] - 1} lags). Holm-adjusted within each family. "
        "A negative statistic means the first method has the lower loss.",
        "",
        *_dm_table(dm["temporal"] + dm["cold_start"]),
        "",
        "## Communication",
        "",
        f"The MLP has {comm['n_params']:,} parameters ({_kb(comm['model_bytes'])} as float64). Each round a "
        f"client downloads and uploads one model: {_kb(comm['bytes_per_round_per_client'])} per round, "
        f"{_kb(comm['bytes_per_client_total'])} over {comm['rounds']} rounds, "
        f"{_kb(comm['bytes_all_clients_total'])} for all seven clients. Centralising would ship at least "
        f"{_kb(comm['raw_readings_bytes_total'])} ({comm['raw_readings_note']}); the point of federation "
        "here is "
        "not fewer bytes but that the readings stay put.",
        "",
        "## Graph signatures and clusters",
        "",
        "| Client | Site | Climate | Meters | Cluster | " + " | ".join(summary["signature_features"]) + " |",
        "|---|---|---|---:|---:|" + "---:|" * len(summary["signature_features"]),
        *[
            f"| {c['id']} | {c['site']} | {c['climate']} | {c['meters']} | "
            f"{summary['signatures'][c['id']]['cluster']} | "
            + " | ".join(f"{v:.2f}" for v in summary["signatures"][c["id"]]["raw"])
            + " |"
            for c in summary["clients"]
        ],
        "",
        *_signature_check(summary.get("signature_check") or {}),
        "## Threat model",
        "",
        THREAT_MODEL.format(
            n_params=comm["n_params"],
            model=_kb(comm["model_bytes"]),
            n_sig=len(summary["signature_features"]),
        ),
        "",
        "## Limitations",
        "",
        "- Seven clients from five sites is a small federation; differences between strategies are reported "
        "with their seed spread and DM tests, not as general laws.",
        "- Seeds vary training randomness only. The test year is one year; sampling variation across "
        "buildings "
        "and years is not captured by the ± figures.",
        "- No past load is used, so these are weather-driven baseline forecasts, not short-horizon "
        "autoregressive forecasts; CV(RMSE) values are not comparable to the latter.",
        "- Eagle's chilled-water values are not in kWh (data card); per-meter normalisation makes the "
        "metrics "
        "unit-free, but its absolute values are never interpreted.",
        "- LightGBM uses a seeded half of each client's training rows (a quarter in the cold-start fits) "
        "to "
        "bound run time.",
        "- The DM tests use squared error, to match CV(RMSE). The verdicts depend on that choice: on seed 0, "
        "absolute error finds the pooled MLP ahead of FedAvg on more clients than squared error does, so the "
        "per-client counts above flatter federation if anything. The five most extreme days carry under a "
        "sixth of any client's loss differential, so no single outage decides a test.",
        "- BDG2 has a few extreme test hours (one Fox meter reads up to 300 times its 2016 mean). The "
        "headline "
        "medians are robust to them; pooled squared errors are not, which is why the convergence chart plots "
        "CV(RMSE).",
        "- The client stores' chilled-water connections are placeholders inferred from the meters; BDG2 does "
        "not describe the plants or loops that supply its buildings.",
        "- No Doha or Gulf building is in this data. Hot US sites are a climate proxy, not evidence about "
        "Qatari buildings.",
        "",
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------------- charts


def _method_chart(summary: Mapping[str, Any]) -> str:
    t = summary["temporal"]
    methods = sorted(t, key=lambda m: t[m]["cv_rmse"]["mean"])
    width, left, right, top, row = 760, 220, 70, 76, 30
    height = top + row * len(methods) + 36
    hi = max(t[m]["cv_rmse"]["mean"] + t[m]["cv_rmse"]["sd"] for m in methods)
    ticks = nice_ticks(0.0, hi)
    xmax = ticks[-1]

    def x(v: float) -> float:
        return left + v / xmax * (width - left - right)

    svg = Svg(
        width,
        height,
        "Mean client CV(RMSE) by method, temporal split",
        "Horizontal bars: mean over clients of the per-client median CV(RMSE) on 2017, mean over seeds, with "
        "seed standard deviation. Colour shows where the training data has to go.",
    )
    svg.text(16, 24, "Forecast error by method (lower is better)", cls="ink", size=15, weight="600")
    svg.text(16, 42, "Mean client CV(RMSE) %, test year 2017, mean ± sd over seeds", cls="ink2", size=12)
    legend = [("s1", "Data stays local"), ("s2", "Federated (weights leave)"), ("s3", "Raw data pooled")]
    if any(m in t for m in NAIVE):
        legend.append(("muted", "Naive: a past reading"))
    svg.legend(16, 64, legend)
    for tick in ticks:
        svg.line(x(tick), top - 6, x(tick), height - 30, "grid")
        svg.text(x(tick), height - 14, fmt(tick), cls="muted", size=11, anchor="middle")
    for i, m in enumerate(methods):
        y = top + i * row + row / 2
        mean, sd = t[m]["cv_rmse"]["mean"], t[m]["cv_rmse"]["sd"]
        cls = FAMILY.get(m, "s2")
        svg.text(left - 10, y + 4, LABELS[m], cls="ink2", size=12, anchor="end")
        svg.hbar(x(0), x(mean), y, thickness=16, cls=cls, tip=f"{LABELS[m]}: {mean:.1f} ± {sd:.1f} %")
        if sd > 0:
            svg.line(x(mean - sd), y, x(mean + sd), y, "whisker")
        svg.text(x(mean + sd) + 6, y + 4, f"{mean:.1f}", cls="ink", size=12)
    svg.line(x(0), top - 6, x(0), height - 30, "axis")
    return svg.render()


def _seed_text(seeds: Sequence[int]) -> str:
    return f"seed {seeds[0]}" if len(seeds) == 1 else f"mean over {len(seeds)} seeds"


def _convergence_sentence(summary: Mapping[str, Any]) -> str:
    curves = summary["convergence_cv_rmse"]
    parts = []
    for s in ("fedavg", "fedprox", "clustered_fedavg"):
        if s in curves:
            ordered = sorted(curves[s].items(), key=lambda kv: int(kv[0]))
            (r0, v0), (r1, v1) = ordered[0], ordered[-1]
            parts.append(f"{LABELS[s]} {v0:.1f} % at round {r0} to {v1:.1f} % at round {r1}")
    reference = next(iter(summary["convergence_cv_rmse"].get("central_mlp", {}).values()), None)
    pooled = f"; the pooled MLP ends at {reference:.1f} %" if reference is not None else ""
    return (
        "Mean client CV(RMSE) of the shared models during training "
        f"({_seed_text(summary['convergence_seeds'])}): "
        + "; ".join(parts)
        + pooled
        + ". This is the shared model before any fine-tuning, so the clustered curve uses each client's "
        "cluster model."
    )


def _spread(ys: list[float], gap: float) -> list[float]:
    """Nudge label positions apart (keeping their order) so no two are closer than ``gap``."""
    order = sorted(range(len(ys)), key=lambda k: ys[k])
    out = list(ys)
    for a, b in pairwise(order):
        out[b] = max(out[b], out[a] + gap)
    return out


def _convergence_chart(summary: Mapping[str, Any]) -> str:
    curves = summary["convergence_cv_rmse"]
    strategies = [s for s in ("fedavg", "fedprox", "clustered_fedavg") if s in curves]
    width, height, left, right, top, bottom = 760, 340, 64, 170, 70, 40
    rounds = sorted({int(r) for s in strategies for r in curves[s]})
    values = [v for s in strategies for v in curves[s].values()]
    reference = next(iter(curves.get("central_mlp", {}).values()), None)
    if reference is not None:
        values.append(reference)
    ticks = nice_ticks(min(values), max(values))
    ylow, ytop, rmax = ticks[0], ticks[-1], max(rounds)

    def x(r: float) -> float:
        return left + r / rmax * (width - left - right)

    def y(v: float) -> float:
        return top + (1 - (v - ylow) / (ytop - ylow)) * (height - top - bottom)

    seeds = _seed_text(summary["convergence_seeds"])
    svg = Svg(
        width,
        height,
        "Test error of the shared federated models by round",
        f"Lines: mean client CV(RMSE) on 2017 of the shared model after each round, {seeds}. Dashed line: "
        "the "
        "pooled MLP after the same training budget. The axis does not start at zero.",
    )
    svg.text(16, 24, "Shared-model test error by round", cls="ink", size=15, weight="600")
    svg.text(
        16, 42, f"Mean client CV(RMSE) % on 2017, {seeds}; axis does not start at zero", cls="ink2", size=12
    )
    items = [(SERIES[i], LABELS[s]) for i, s in enumerate(strategies)]
    svg.legend(16, 62, items, kind="line")
    for tick in ticks:
        svg.line(left, y(tick), width - right, y(tick), "grid")
        svg.text(left - 8, y(tick) + 4, fmt(tick), cls="muted", size=11, anchor="end")
    for r in nice_ticks(0, rmax):
        if r <= rmax:
            svg.text(x(r), height - bottom + 18, f"{r:.0f}", cls="muted", size=11, anchor="middle")
    svg.text(width - right, height - 6, "round", cls="muted", size=11, anchor="end")
    labels: list[tuple[float, str]] = []
    for i, s in enumerate(strategies):
        pts = [(x(int(r)), y(v)) for r, v in sorted(curves[s].items(), key=lambda kv: int(kv[0]))]
        svg.polyline(pts, f"{SERIES[i]} line", LABELS[s])
        last = pts[-1]
        final = curves[s][str(rmax)]
        svg.dot(last[0], last[1], SERIES[i], f"{LABELS[s]}, round {rmax}: {final:.1f} %")
        labels.append((last[1], f"{LABELS[s]} {final:.1f} %"))
    if reference is not None:
        svg.line(left, y(reference), width - right, y(reference), "ref")
        labels.append((y(reference), f"Pooled MLP {reference:.1f} %"))
    placed = _spread([ly for ly, _ in labels], 14.0)
    for (_, text), ly in zip(labels, placed, strict=True):
        svg.text(width - right + 10, ly + 4, text, cls="ink2", size=11)
    return svg.render()


def _cold_chart(summary: Mapping[str, Any]) -> str:
    cold = summary["cold_start"]
    methods = [m for m in ("fedavg", "clustered_by_signature", "central_mlp") if m in cold]
    ids = [c["id"] for c in summary["clients"]]
    width, left, right, top, row = 760, 120, 40, 80, 30
    height = top + row * len(ids) + 36
    hi = max(cold[m]["per_client"][c]["cv_rmse"] for m in methods for c in ids)
    ticks = nice_ticks(0.0, hi)
    xmax = ticks[-1]

    def x(v: float) -> float:
        return left + v / xmax * (width - left - right)

    svg = Svg(
        width,
        height,
        "Cold-start CV(RMSE) per held-out client",
        "Dots: median CV(RMSE) on 2017 of each held-out client, mean over seeds, for three ways to forecast "
        "a "
        "client that has trained on nothing.",
    )
    svg.text(16, 24, "Cold start: forecasting a client that never trained", cls="ink", size=15, weight="600")
    svg.text(16, 42, "Held-out client's median CV(RMSE) %, 2017, mean over seeds", cls="ink2", size=12)
    svg.legend(16, 64, [(SERIES[i], LABELS[m]) for i, m in enumerate(methods)])
    for tick in ticks:
        svg.line(x(tick), top - 6, x(tick), height - 30, "grid")
        svg.text(x(tick), height - 14, fmt(tick), cls="muted", size=11, anchor="middle")
    for j, c in enumerate(ids):
        y = top + j * row + row / 2
        svg.text(left - 10, y + 4, c, cls="ink2", size=12, anchor="end")
        values = [cold[m]["per_client"][c]["cv_rmse"] for m in methods]
        svg.line(x(min(values)), y, x(max(values)), y, "grid")
        for i, (m, v) in enumerate(zip(methods, values, strict=True)):
            svg.dot(x(v), y, SERIES[i], f"{c}, {LABELS[m]}: {v:.1f} %")
    return svg.render()


def charts(summary: Mapping[str, Any]) -> dict[str, str]:
    """File name -> SVG text."""
    out = {"fl_temporal.svg": _method_chart(summary), "fl_convergence.svg": _convergence_chart(summary)}
    if summary["cold_start"]:
        out["fl_cold_start.svg"] = _cold_chart(summary)
    return out
