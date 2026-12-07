"""What client-level differential privacy costs the federated forecaster, measured.

Secure aggregation is on by default and changes nothing but rounding: the study checks that
on one seed by running FedAvg with it and without it. Differential privacy is offered, not
on by default (ADR 0021): DP-FedAvg (McMahan et al., 2018) at a grid of noise multipliers,
each scored like every other method (mean client CV(RMSE) on 2017) against FedAvg without DP
on the same seeds, on the temporal split and on leave-one-site-out cold start.

The grid, chosen to answer "what does a given epsilon cost" in one pass:

* ``clip-only``: clipping and equal client weights with no noise (epsilon infinite), which
  separates what DP-FedAvg's changes to aggregation cost from what the noise costs;
* noise calibrated to epsilon 16, 4 and 1 at delta 1e-5 over the run's rounds (the exact
  accountant), the range in which a guarantee means something;
* the noise multipliers 0.1, 0.3 and 1, where the cost should become small, to show where
  that happens (their epsilon is far too large to protect anyone).

The clip norm is the median client update norm of a non-private FedAvg run on seed 0, which
sees training data only. Choosing it, the round count and the learning rate on the same data
is not counted in epsilon (Papernot and Steinke, 2022); nothing else was tuned under DP.
A constant forecast (each meter's 2016 mean) is the floor: it learns nothing and shares nothing.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import numpy.typing as npt

from barid.data.bdg2 import client as spec_of
from barid.federated.accountant import (
    DEFAULT_DELTA,
    calibrate_noise,
    epsilon_exact,
    epsilon_rdp,
    epsilon_zcdp,
)
from barid.federated.dataset import ClientData
from barid.federated.evaluation import ClientScore, score_client
from barid.federated.model import Params, fingerprint, predict
from barid.federated.secagg import Ring
from barid.federated.strategies import (
    FedConfig,
    PrivacyConfig,
    RoundRecord,
    fine_tune,
    run_federated,
)
from barid.stats.svg import SERIES, Svg, fmt, nice_ticks

__all__ = [
    "STRATEGY",
    "DPSetting",
    "PrivacyOutcome",
    "PrivacyStudy",
    "privacy_chart",
    "privacy_markdown",
    "privacy_results",
    "run_privacy_study",
    "site_folds",
    "spread_labels",
]

F64 = npt.NDArray[np.float64]
Log = Callable[[str], None]
Scores = dict[str, dict[int, dict[str, ClientScore]]]
"""setting label -> seed -> client -> score."""

STRATEGY = "dp_fedavg"


def _quiet(_: str) -> None:
    return None


def site_folds(clients: Sequence[ClientData]) -> list[tuple[str, list[ClientData]]]:
    """Clients grouped by site, in first-seen order: the leave-one-site-out folds."""
    folds: dict[str, list[ClientData]] = {}
    for c in clients:
        folds.setdefault(spec_of(c.id).site, []).append(c)
    return list(folds.items())


@dataclass(frozen=True, slots=True)
class DPSetting:
    label: str
    noise_multiplier: float
    target_epsilon: float | None = None


@dataclass(frozen=True, slots=True)
class PrivacyStudy:
    target_epsilons: tuple[float, ...] = (16.0, 4.0, 1.0)
    noise_multipliers: tuple[float, ...] = (0.1, 0.3, 1.0)
    seeds: tuple[int, ...] = (0, 1, 2)
    clip_quantile: float = 0.5
    delta: float = DEFAULT_DELTA
    cold_start: bool = True

    def settings(self, rounds: int) -> list[DPSetting]:
        """Every setting, in increasing order of noise."""
        grid = [DPSetting("clip-only", 0.0)]
        grid += [DPSetting(f"z{z:g}", z) for z in self.noise_multipliers]
        grid += [
            DPSetting(f"eps{e:g}", calibrate_noise(e, rounds, self.delta), e) for e in self.target_epsilons
        ]
        return sorted(grid, key=lambda s: s.noise_multiplier)


@dataclass(slots=True)
class PrivacyOutcome:
    """Everything the privacy report needs."""

    study: PrivacyStudy
    settings: list[DPSetting]
    rounds: int
    clip: float
    norm_quantiles: dict[str, float]
    secagg_check: dict[str, float]
    constant: dict[str, ClientScore]
    temporal: Scores = field(default_factory=dict)
    fine_tuned: Scores = field(default_factory=dict)
    cold_start: Scores = field(default_factory=dict)
    records: list[RoundRecord] = field(default_factory=list)
    """Seed 0's rounds of every setting, without weights, for the federation store."""
    final_models: dict[str, Params] = field(default_factory=dict)
    diverged: dict[str, list[int]] = field(default_factory=dict)
    """Setting -> [client-rounds whose local training diverged, client-rounds in all], temporal runs."""


def _predictor(model: Params) -> Callable[[npt.NDArray[np.float32]], F64]:
    """Predictions of ``model``; a model drowned in noise may overflow, which scores as it is."""

    def run(rows: npt.NDArray[np.float32]) -> F64:
        with np.errstate(over="ignore", invalid="ignore"):
            return predict(model, rows)

    return run


def _mean_cv(clients: Sequence[ClientData], model: Params) -> float:
    return float(np.mean([score_client(c, _predictor(model)).summary()["cv_rmse"] for c in clients]))


def _calibrate(
    clients: Sequence[ClientData], fed: FedConfig, study: PrivacyStudy, seed: int
) -> tuple[float, dict[str, float], dict[str, float]]:
    """Clip norm from a non-private run's update norms, and the secure-aggregation check.

    The run without secure aggregation is the only place a client's update norm is visible;
    each client could compute its own, and only the quantile is used.
    """
    norms: list[float] = []

    def collect(record: RoundRecord) -> None:
        norms.extend(p.update_norm for p in record.participants if p.update_norm is not None)

    plain_config = replace(fed, privacy=PrivacyConfig(secure_aggregation=False))
    plain = run_federated(clients, plain_config, seed, strategy="fedavg", recorder=collect)
    secure = run_federated(clients, replace(fed, privacy=PrivacyConfig()), seed, strategy="fedavg")
    values = np.asarray(norms)
    quantiles = {f"q{int(q * 100):02d}": float(np.quantile(values, q)) for q in (0.1, 0.25, 0.5, 0.75, 0.9)}
    ring = Ring()
    check = {
        "seed": float(seed),
        "max_abs_weight_difference": max(
            float(np.max(np.abs(a - b))) for a, b in zip(plain, secure, strict=True)
        ),
        "rounding_bound_per_round": len(clients) * 2.0 ** -(ring.fraction_bits + 1),
        "cv_rmse_without": _mean_cv(clients, plain),
        "cv_rmse_with": _mean_cv(clients, secure),
        "identical_weights": float(fingerprint(plain) == fingerprint(secure)),
    }
    return float(np.quantile(values, study.clip_quantile)), quantiles, check


def _dp_config(fed: FedConfig, setting: DPSetting, clip: float, delta: float) -> FedConfig:
    return replace(
        fed, privacy=PrivacyConfig(clip=clip, noise_multiplier=setting.noise_multiplier, delta=delta)
    )


def run_privacy_study(
    clients: Sequence[ClientData], fed: FedConfig, study: PrivacyStudy, log: Log = _quiet
) -> PrivacyOutcome:
    """Run the DP-FedAvg grid: temporal split, local fine-tuning and leave-one-site-out cold start."""
    first = study.seeds[0]
    clip, quantiles, check = _calibrate(clients, fed, study, first)
    log(f"privacy: clip norm {clip:.4g} (median client update norm); secure aggregation check {check}")
    outcome = PrivacyOutcome(
        study=study,
        settings=study.settings(fed.rounds),
        rounds=fed.rounds,
        clip=clip,
        norm_quantiles=quantiles,
        secagg_check=check,
        constant={c.id: score_client(c, lambda rows: np.ones(rows.shape[0])) for c in clients},
    )
    folds = site_folds(clients) if study.cold_start else []
    for setting in outcome.settings:
        config = _dp_config(fed, setting, clip, study.delta)
        tally = outcome.diverged.setdefault(setting.label, [0, 0])
        for seed in study.seeds:

            def record(
                r: RoundRecord,
                label: str = setting.label,
                keep: bool = seed == first,
                tally: list[int] = tally,
            ) -> None:
                tally[0] += r.n_diverged
                tally[1] += len(r.participants)
                if keep:
                    outcome.records.append(replace(r, params=[], variant=label))

            model = run_federated(clients, config, seed, strategy=STRATEGY, recorder=record)
            if seed == first:
                outcome.final_models[setting.label] = model
            outcome.temporal.setdefault(setting.label, {})[seed] = {
                c.id: score_client(c, _predictor(model)) for c in clients
            }
            with np.errstate(over="ignore", invalid="ignore"):
                tuned = {c.id: fine_tune(model, c, fed, seed) for c in clients}
            outcome.fine_tuned.setdefault(setting.label, {})[seed] = {
                c.id: score_client(c, _predictor(tuned[c.id])) for c in clients
            }
            for _, held_out in folds:
                held = {c.id for c in held_out}
                fold_model = run_federated(
                    [c for c in clients if c.id not in held], config, seed, strategy=STRATEGY
                )
                for newcomer in held_out:
                    outcome.cold_start.setdefault(setting.label, {}).setdefault(seed, {})[newcomer.id] = (
                        score_client(newcomer, _predictor(fold_model))
                    )
        log(f"privacy: {setting.label} (noise multiplier {setting.noise_multiplier:.4g}) done")
    return outcome


# ------------------------------------------------------------------------------------- results


def _stats(values: Sequence[float]) -> dict[str, float | None]:
    """Mean and sd over seeds; None for both when a model's error is not finite (it overflowed)."""
    array = np.asarray(values, dtype=float)
    if not np.all(np.isfinite(array)):
        return {"mean": None, "sd": None}
    return {
        "mean": round(float(array.mean()), 2),
        "sd": round(float(array.std(ddof=1)) if array.size > 1 else 0.0, 2),
    }


def _round(value: float) -> float | None:
    return round(value, 2) if math.isfinite(value) else None


def _mean_over_clients(by_client: Mapping[str, ClientScore], ids: Sequence[str], key: str) -> float:
    values = [by_client[c].summary()[key] for c in ids]
    return float(np.mean(np.abs(values) if key == "nmbe" else values))


def _block(by_seed: Mapping[int, Mapping[str, ClientScore]], ids: Sequence[str]) -> dict[str, Any]:
    seeds = sorted(by_seed)
    return {
        "cv_rmse": _stats([_mean_over_clients(by_seed[s], ids, "cv_rmse") for s in seeds]),
        "abs_nmbe": _stats([_mean_over_clients(by_seed[s], ids, "nmbe") for s in seeds]),
        "per_client": {
            c: _round(float(np.mean([by_seed[s][c].summary()["cv_rmse"] for s in seeds]))) for c in ids
        },
    }


def _paired_cost(
    dp: Mapping[int, Mapping[str, ClientScore]],
    base: Mapping[int, Mapping[str, ClientScore]],
    ids: Sequence[str],
) -> dict[str, float | None]:
    """CV(RMSE) points lost against the non-private model, paired by seed."""
    seeds = sorted(set(dp) & set(base))
    return _stats(
        [
            _mean_over_clients(dp[s], ids, "cv_rmse") - _mean_over_clients(base[s], ids, "cv_rmse")
            for s in seeds
        ]
    )


def _finite(value: float | None) -> float | None:
    return None if value is None or math.isinf(value) else round(value, 4)


def privacy_results(
    privacy: PrivacyOutcome,
    ids: Sequence[str],
    scores: Mapping[str, Mapping[int, Mapping[str, ClientScore]]],
    cold_fedavg: Mapping[int, Mapping[str, ClientScore]],
) -> dict[str, Any]:
    """The privacy report as JSON-ready data.

    ``scores`` are the experiment's temporal scores by method; ``cold_fedavg`` its cold-start
    FedAvg scores by seed, the non-private references the DP settings are paired with.
    """
    study = privacy.study
    seeds = list(study.seeds)
    fedavg = {s: scores["fedavg"][s] for s in seeds if s in scores["fedavg"]}
    n = len(ids)
    rows: list[dict[str, Any]] = []
    for setting in privacy.settings:
        z = setting.noise_multiplier
        row: dict[str, Any] = {
            "label": setting.label,
            "noise_multiplier": round(z, 4),
            "target_epsilon": setting.target_epsilon,
            "epsilon": _finite(epsilon_exact(z, privacy.rounds, study.delta)),
            "epsilon_rdp": _finite(epsilon_rdp(z, privacy.rounds, study.delta)),
            "epsilon_zcdp": _finite(epsilon_zcdp(z, privacy.rounds, study.delta)),
            "epsilon_one_colluder": _finite(
                epsilon_exact(z * math.sqrt((n - 1) / n), privacy.rounds, study.delta)
            ),
            "noise_sd_of_mean_update": round(z * privacy.clip / n, 6),
            "temporal": _block(privacy.temporal[setting.label], ids),
            "temporal_cost": _paired_cost(privacy.temporal[setting.label], fedavg, ids),
            "fine_tuned": _block(privacy.fine_tuned[setting.label], ids),
            "diverged_client_rounds": privacy.diverged.get(setting.label, [0, 0])[0],
            "client_rounds": privacy.diverged.get(setting.label, [0, 0])[1],
        }
        if privacy.cold_start:
            row["cold_start"] = _block(privacy.cold_start[setting.label], ids)
            row["cold_start_cost"] = _paired_cost(privacy.cold_start[setting.label], cold_fedavg, ids)
        rows.append(row)
    constant = {c: privacy.constant[c].summary()["cv_rmse"] for c in ids}
    references = {
        "fedavg": _block(fedavg, ids),
        "local_lgbm": _block({s: scores["local_lgbm"][s] for s in seeds}, ids),
        "local_mlp": _block({s: scores["local_mlp"][s] for s in seeds}, ids),
        "fedavg_ft": _block({s: scores["fedavg_ft"][s] for s in seeds}, ids),
        "constant": {"cv_rmse": round(float(np.mean(list(constant.values()))), 2), "per_client": constant},
    }
    if cold_fedavg:
        references["cold_start_fedavg"] = _block(cold_fedavg, ids)
    ring = Ring()
    return {
        "generated_by": "barid federated run",
        "seeds": seeds,
        "rounds": privacy.rounds,
        "n_clients": n,
        "delta": study.delta,
        "adjacency": "zero-out: one client's data replaced by none (its clipped update set to zero)",
        "accountant": "exact Gaussian composition (mu-GDP); RDP and zCDP alongside as upper bounds",
        "clip": {
            "value": round(privacy.clip, 6),
            "quantile": study.clip_quantile,
            "update_norm_quantiles": {k: round(v, 6) for k, v in privacy.norm_quantiles.items()},
            "source": f"client update norms of non-private FedAvg, seed {seeds[0]}, training year only",
        },
        "secure_aggregation": {
            "ring_bits": ring.bits,
            "fraction_bits": ring.fraction_bits,
            "seed": int(privacy.secagg_check["seed"]),
            "max_abs_weight_difference": privacy.secagg_check["max_abs_weight_difference"],
            "rounding_bound_per_round": privacy.secagg_check["rounding_bound_per_round"],
            "cv_rmse_without": round(privacy.secagg_check["cv_rmse_without"], 4),
            "cv_rmse_with": round(privacy.secagg_check["cv_rmse_with"], 4),
            "identical_weights": bool(privacy.secagg_check["identical_weights"]),
        },
        "references": references,
        "settings": rows,
    }


# ------------------------------------------------------------------------------------ markdown


def _cv(value: float | None) -> str:
    if value is None:
        return "not finite"
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.1f}"


def _pm(stat: Mapping[str, float | None]) -> str:
    mean, sd = stat["mean"], stat["sd"]
    if mean is None or sd is None:
        return "not finite"
    return f"{_cv(mean)} ± {_cv(sd)}"


def _eps(value: float | None) -> str:
    if value is None:
        return "∞"
    return f"{value:,.0f}" if value >= 100 else f"{value:.3g}"


SIGMA = "\N{GREEK SMALL LETTER SIGMA}"
HEADLINE_EPSILON = 4.0
"""The guarantee the summary leads with: moderate, and common in published DP deployments."""
WEAK_EPSILON = 10.0
"""Above this, the summary calls a guarantee too weak to mean much (e^10 is about 22,000)."""


def _setting_name(row: Mapping[str, Any]) -> str:
    if row["label"] == "clip-only":
        return "Clipping, no noise"
    if row["target_epsilon"] is not None:
        return f"DP at ε = {row['target_epsilon']:g}"
    return f"DP, {SIGMA} = {row['noise_multiplier']:g}"


def _affordable(summary: Mapping[str, Any], points: float) -> Mapping[str, Any] | None:
    """The private setting with the smallest epsilon whose temporal cost is under ``points``."""
    fits = [
        s
        for s in summary["settings"]
        if s["epsilon"] is not None
        and s["temporal_cost"]["mean"] is not None
        and s["temporal_cost"]["mean"] < points
    ]
    return min(fits, key=lambda s: s["epsilon"]) if fits else None


def _in_short(summary: Mapping[str, Any]) -> list[str]:
    sa = summary["secure_aggregation"]
    ref = summary["references"]
    rows = {s["label"]: s for s in summary["settings"]}
    lines = [
        "- **Secure aggregation is on by default and costs nothing.** The server receives only masked "
        f"vectors and decodes their sum. On seed {sa['seed']}, FedAvg with and without it ends with weights "
        f"at most {sa['max_abs_weight_difference']:.1e} apart (fixed-point rounding, at most "
        f"{sa['rounding_bound_per_round']:.1e} per round) and the same mean client CV(RMSE), "
        f"{sa['cv_rmse_with']:.2f} % against {sa['cv_rmse_without']:.2f} %."
    ]
    target = rows.get(f"eps{HEADLINE_EPSILON:g}")
    if target is not None:
        cv = target["temporal"]["cv_rmse"]["mean"]
        useless = cv is None or cv >= ref["constant"]["cv_rmse"]
        verdict = (
            "makes the shared model useless here"
            if useless
            else "costs accuracy the shared model cannot spare"
        )
        lines.append(
            f"- **Differential privacy with a meaningful guarantee {verdict}.** "
            f"At ε = {_eps(target['epsilon'])} (δ = {summary['delta']:g}), DP-FedAvg's mean client CV(RMSE) "
            f"is {_cv(cv)} %, against {_cv(ref['fedavg']['cv_rmse']['mean'])} % for FedAvg without DP, "
            f"{_cv(ref['constant']['cv_rmse'])} % for a constant forecast that learns nothing, and "
            f"{_cv(ref['local_lgbm']['cv_rmse']['mean'])} % for local LightGBM, which shares nothing."
        )
    cheap = _affordable(summary, 2.0)
    if cheap is not None:
        weak = (
            "a guarantee too weak to mean much" if cheap["epsilon"] > WEAK_EPSILON else "a usable guarantee"
        )
        lines.append(
            f"- **The cost stays under two points only at ε = {_eps(cheap['epsilon'])} or weaker** "
            f"({_setting_name(cheap)}: {_cv(cheap['temporal']['cv_rmse']['mean'])} %), {weak}."
        )
    else:
        lines.append("- **No private setting in the grid costs less than two points.**")
    clip = rows.get("clip-only")
    if clip is not None and clip["temporal_cost"]["mean"] is not None:
        cost = clip["temporal_cost"]["mean"]
        source = (
            "the loss comes from the noise, not from the changes DP-FedAvg makes to aggregation"
            if cost <= 1.0
            else "part of the loss comes from those changes, before any noise"
        )
        lines.append(
            "- Clipping with equal client weights and no noise gives "
            f"{_cv(clip['temporal']['cv_rmse']['mean'])} % ({cost:+.1f} points against FedAvg): {source}."
        )
    lines.append(
        f"- **Why, with {summary['n_clients']} clients:** the noise is calibrated to one client's largest "
        "possible influence on the sum, so its share of the average shrinks only as clients are added. Over "
        "the run the signal grows with the rounds and so does the noise needed for a fixed ε; at fixed ε "
        "their ratio is set by the number of clients, and seven is far too few. DP-FedAvg reaches a small "
        "cost with thousands of clients (McMahan et al., 2018), not with a handful."
    )
    lines.append(
        "- **The headline does not change:** each client's own model beats every shared one on these meters "
        f"(local LightGBM {_cv(ref['local_lgbm']['cv_rmse']['mean'])} %). Privacy, not accuracy, is the "
        "reason to federate, and differential privacy makes the shared model worse still. What secure "
        "aggregation buys, at no cost, is that no one, the server included, sees one building's update."
    )
    return lines


def _table(summary: Mapping[str, Any]) -> list[str]:
    cold = "cold_start" in summary["settings"][0]
    columns = [
        "Setting",
        SIGMA,
        "ε (exact)",
        "ε (RDP)",
        "DP-FedAvg CV(RMSE) %",
        "Points lost to FedAvg without DP (negative: better)",
    ]
    columns += ["Fine-tuned locally %"]
    if cold:
        columns += ["Cold start %", "Points lost, cold start"]

    def line(cells: Sequence[str]) -> str:
        padded = [*cells, *[""] * (len(columns) - len(cells))]
        return "| " + " | ".join(padded) + " |"

    rows = [line(columns), "|---|" + "---:|" * (len(columns) - 1)]
    for s in summary["settings"]:
        cells = [
            _setting_name(s),
            f"{s['noise_multiplier']:.3g}",
            _eps(s["epsilon"]),
            _eps(s["epsilon_rdp"]),
            _pm(s["temporal"]["cv_rmse"]),
            _pm(s["temporal_cost"]),
            _pm(s["fine_tuned"]["cv_rmse"]),
        ]
        if cold:
            cells += [_pm(s["cold_start"]["cv_rmse"]), _pm(s["cold_start_cost"])]
        rows.append(line(cells))
    ref = summary["references"]
    fedavg = ["FedAvg without DP (the default)", "0", "∞", "∞", _pm(ref["fedavg"]["cv_rmse"]), "0"]
    fedavg.append(_pm(ref["fedavg_ft"]["cv_rmse"]))
    if cold and "cold_start_fedavg" in ref:
        fedavg += [_pm(ref["cold_start_fedavg"]["cv_rmse"]), "0"]
    rows.append(line(fedavg))
    for name, key in (
        ("Local LightGBM (shares nothing)", "local_lgbm"),
        ("Local MLP (shares nothing)", "local_mlp"),
    ):
        rows.append(line([name, "", "0", "0", _pm(ref[key]["cv_rmse"])]))
    constant = _cv(ref["constant"]["cv_rmse"])
    rows.append(line(["Constant forecast, each meter's 2016 mean", "", "0", "0", constant, "", "", constant]))
    return rows


METHOD = (
    "1. Each round every client trains locally from the global model, exactly as in plain FedAvg.",
    "2. It clips its update (new weights minus the global model) to Euclidean norm C.",
    f"3. It adds its share of Gaussian noise, N(0, {SIGMA}²C²/n), to every weight.",
    "4. It encodes the result as 64-bit fixed-point numbers and adds its pairwise masks.",
    f"5. The server sums the masked vectors; the masks cancel, leaving the clipped updates "
    f"+ N(0, {SIGMA}²C²).",
    "6. The server adds the sum divided by n to the global model: every client counts once.",
    "7. Neighbouring federations differ in one client's data (zero-out), so a round has sensitivity C.",
    f"8. The accountant composes the rounds exactly: T Gaussian rounds at noise {SIGMA} are √T/{SIGMA}-GDP.",
    "9. ε is the smallest value with δ(ε) ≤ δ for that GDP; RDP and zCDP bounds are shown beside it.",
    "10. The non-private reference is the default FedAvg (sample-weighted, unclipped) on the same seeds.",
)

SIMULATED = (
    "| Piece | In this simulation | A deployment adds |",
    "|---|---|---|",
    "| Parties | every client and the server run in one process | separate machines, authenticated "
    "channels |",
    "| Pairwise mask seeds | 128 bits from the operating system's random source, handed to both clients | "
    "Diffie-Hellman key agreement, public keys signed and relayed by the server |",
    "| Mask expansion | NumPy PCG64 (uniform, not cryptographic) | a cryptographic generator (AES-CTR, "
    "ChaCha20) |",
    "| Dropout | refused loudly: the round fails | Shamir shares of each client's secrets, double masking, a "
    "threshold of survivors |",
    "| DP noise | continuous Gaussian in float64, seeded per client for reproducibility, then rounded to "
    "2^-32 | the distributed discrete Gaussian (Kairouz, Liu and Steinke, 2021) and a cryptographic noise "
    "source; floating-point noise has known attacks (Mironov, 2012) |",
    "| Collusion | none: every client adds its noise share honestly | if c clients collude with the server, "
    "the noise left is (n - c)/n of it; ε for one colluder is in `privacy.json` |",
    "| Server behaviour | honest but curious | a malicious server can lie about dropouts or send different "
    "models; needs verification |",
)

NOT_COVERED = (
    "- Enrolment data: each client's sample count and its graph signature (portfolio mix, floor areas, "
    "training-year cooling degree-days, meter count) are disclosed in the clear.",
    "- Hyperparameters: the clip norm is the median client update norm of a non-private run on the same "
    "training data, and the rounds and learning rate were set without DP; tuning on private data costs "
    "privacy that ε does not count (Papernot and Steinke, 2022).",
    "- Personalised models: fine-tuning on a client's own data never leaves the client, so it changes "
    "nothing for the server, but the fine-tuned model itself has no DP guarantee towards its owner's users.",
    "- Client-level DP protects a whole client (a site's use group) at once; it says nothing finer, such as "
    "one building or one day, that a smaller ε per record would.",
)


def _meaning(summary: Mapping[str, Any]) -> str:
    """One data-driven sentence: what the meaningful guarantees left of the model."""
    constant = summary["references"]["constant"]["cv_rmse"]
    strong = [s for s in summary["settings"] if s["epsilon"] is not None and s["epsilon"] <= WEAK_EPSILON]
    if not strong:
        return ""
    worse = [
        s
        for s in strong
        if s["temporal"]["cv_rmse"]["mean"] is None or s["temporal"]["cv_rmse"]["mean"] >= constant
    ]
    names = ", ".join(f"ε = {_eps(s['epsilon'])}" for s in strong)
    if len(worse) == len(strong):
        return (
            f"Here every setting with ε at or below {WEAK_EPSILON:g} ({names}) leaves a model worse than a "
            f"constant forecast ({_cv(constant)} %): with {summary['n_clients']} clients, a guarantee that "
            "means something and a model that is useful cannot be had together."
        )
    return (
        f"Of the settings with ε at or below {WEAK_EPSILON:g} ({names}), {len(worse)} leave a model worse "
        f"than a constant forecast ({_cv(constant)} %)."
    )


def privacy_markdown(summary: Mapping[str, Any]) -> str:
    clip = summary["clip"]
    rows = summary["settings"]
    diverged = [s for s in rows if s["diverged_client_rounds"]]
    seeds = ", ".join(map(str, summary["seeds"]))
    lines = [
        "# Privacy of the federated forecaster, measured",
        "",
        f"Generated by `barid federated run` (seeds {seeds} for every privacy setting; {summary['rounds']} "
        f"rounds; {summary['n_clients']} clients; δ = {summary['delta']:g}). Same BDG2 meters, features, "
        "model and metric as [results.md](results.md): mean client CV(RMSE) on 2017, lower is better, mean "
        "± sd over seeds. Cold start is leave one site out, as there.",
        "",
        "## In short",
        "",
        *_in_short(summary),
        "",
        "## The epsilon table",
        "",
        "Each private setting against FedAvg without DP on the same seeds; points lost are paired by seed. ε "
        f"is cumulative over all {summary['rounds']} rounds at δ = {summary['delta']:g}, against the server "
        f"and anyone who sees the models. The clip norm C = {clip['value']:.4g} is the median client update "
        f"norm of a non-private run; {SIGMA} is the noise multiplier (noise sd {SIGMA}C on the sum).",
        "",
        *_table(summary),
        "",
        "![Forecast error against epsilon](fl_privacy.svg)",
        "",
    ]
    if diverged:
        counts = "; ".join(
            f"{_setting_name(s)}, {s['diverged_client_rounds']:,} of {s['client_rounds']:,} client-rounds"
            for s in diverged
        )
        lines += [
            "Where the noise swamps the model, local training from it overflows; such a client sends a zero "
            f"update (norm 0, inside any clip bound, so ε is unchanged): {counts}. Errors marked not finite "
            "overflowed.",
            "",
        ]
    lines += [
        "## What ε means here, honestly",
        "",
        "ε bounds how much more likely any outcome of training becomes when one whole client (every meter of "
        "a site's use group, a year of readings) is in the federation rather than out of it: by at most a "
        "factor e^ε, except with probability δ. ε = 1 is a strong guarantee and ε = 4 a moderate one; ε in "
        "the tens is weak, and ε in the hundreds or more promises almost nothing. " + _meaning(summary),
        "",
        "## Method",
        "",
        *METHOD,
        "",
        "## What is simulated, and what a deployment adds",
        "",
        *SIMULATED,
        "",
        "## What ε does not cover",
        "",
        *NOT_COVERED,
        "",
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------------------- chart


def privacy_chart(summary: Mapping[str, Any]) -> str:
    """Mean client CV(RMSE) against epsilon (log scale), with the non-private references."""
    rows = summary["settings"]
    ref = summary["references"]
    finite = [s for s in rows if s["epsilon"] is not None]
    series = [("temporal", "Temporal split", SERIES[0])]
    if "cold_start" in rows[0]:
        series.append(("cold_start", "Cold start", SERIES[1]))
    values = [
        s[key]["cv_rmse"]["mean"]
        for s in rows
        for key, _, _ in series
        if s[key]["cv_rmse"]["mean"] is not None
    ]
    references = [
        ("FedAvg, no DP", ref["fedavg"]["cv_rmse"]["mean"]),
        ("Local LightGBM", ref["local_lgbm"]["cv_rmse"]["mean"]),
        ("Constant forecast", ref["constant"]["cv_rmse"]),
    ]
    values += [v for _, v in references]
    log_y = max(values) / max(min(values), 1e-9) > 10
    width, height, left, right, top, bottom = 780, 360, 96, 170, 80, 46

    def ty(v: float) -> float:
        return math.log10(v) if log_y else v

    lo, hi = min(ty(v) for v in values), max(ty(v) for v in values)
    ticks = [float(t) for t in range(math.floor(lo), math.ceil(hi) + 1)] if log_y else nice_ticks(0.0, hi)
    ylow, ytop = ticks[0], ticks[-1]
    eps = [math.log10(s["epsilon"]) for s in finite]
    xlo, xhi = (min(eps), max(eps)) if eps else (0.0, 1.0)
    slots = (width - left - right) * 0.86

    def x(row: Mapping[str, Any]) -> float:
        if row["epsilon"] is None:
            return width - right
        span = xhi - xlo or 1.0
        return left + (math.log10(row["epsilon"]) - xlo) / span * slots

    def y(v: float) -> float:
        return top + (1 - (ty(v) - ylow) / (ytop - ylow or 1.0)) * (height - top - bottom)

    svg = Svg(
        width,
        height,
        "Forecast error of DP-FedAvg against its privacy budget",
        "Dots: mean client CV(RMSE) on 2017 of DP-FedAvg at each privacy setting, mean over seeds, on the "
        "temporal split and on leave-one-site-out cold start. Epsilon on a log scale at delta 1e-5; the "
        "right edge is clipping without noise (no guarantee). Dashed lines: FedAvg without DP, local "
        "LightGBM and a constant forecast." + (" The error axis is logarithmic." if log_y else ""),
    )
    svg.text(16, 24, "What differential privacy costs, seven clients", cls="ink", size=15, weight="600")
    sub = "Mean client CV(RMSE) %, 2017" + (" (log scale)" if log_y else "") + "; lower ε is more private"
    svg.text(16, 42, sub, cls="ink2", size=12)
    svg.legend(16, 64, [(cls, label) for _, label, cls in series], kind="line")
    for tick in ticks:
        svg.line(left, y(10**tick if log_y else tick), width - right, y(10**tick if log_y else tick), "grid")
        label = f"{10**tick:,.0f}" if log_y else fmt(tick)
        svg.text(left - 8, y(10**tick if log_y else tick) + 4, label, cls="muted", size=11, anchor="end")
    for row in rows:
        svg.text(x(row), height - bottom + 18, _eps(row["epsilon"]), cls="muted", size=11, anchor="middle")
    svg.text(width - right, height - 8, "ε (δ = 1e-5)", cls="muted", size=11, anchor="end")
    for key, label, cls in series:
        points = [
            (x(s), y(s[key]["cv_rmse"]["mean"]), s)
            for s in reversed(rows)
            if s[key]["cv_rmse"]["mean"] is not None
        ]
        svg.polyline([(px, py) for px, py, _ in points], f"{cls} line", label)
        for px, py, s in points:
            svg.dot(
                px,
                py,
                cls,
                f"{label}, {_setting_name(s)}, ε {_eps(s['epsilon'])}: {_cv(s[key]['cv_rmse']['mean'])} %",
            )
    placed = []
    for name, value in references:
        svg.line(left, y(value), width - right, y(value), "ref")
        placed.append((y(value), f"{name} {_cv(value)} %"))
    for (_, text), ly in zip(placed, spread_labels([p for p, _ in placed], 14.0), strict=True):
        svg.text(width - right + 10, ly + 4, text, cls="ink2", size=11)
    return svg.render()


def spread_labels(ys: list[float], gap: float) -> list[float]:
    """Nudge label positions apart (keeping their order) so no two are closer than ``gap``."""
    order = sorted(range(len(ys)), key=lambda k: ys[k])
    out = list(ys)
    for a, b in itertools.pairwise(order):
        out[b] = max(out[b], out[a] + gap)
    return out
