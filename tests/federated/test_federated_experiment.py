"""The whole experiment, report and charts on tiny synthetic clients."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from barid.federated import experiment as fed_experiment
from barid.federated import privacy as fed_privacy
from barid.federated.cli import build_federation_store, write_report
from barid.federated.dataset import ClientData
from barid.federated.experiment import METHODS, ExperimentConfig, Outcome, client_records, run_experiment
from barid.federated.gbm import GBMConfig
from barid.federated.model import MLPConfig
from barid.federated.privacy import PrivacyStudy, run_privacy_study
from barid.federated.report import charts, results, results_markdown
from barid.federated.signature import SIGNATURE_FEATURES, Standardiser
from barid.federated.strategies import FedConfig
from barid.store import open_store

IDS = ("fox_edu", "bull_edu", "cockatoo", "eagle")


@pytest.fixture(scope="module")
def experiment(make_client: Callable[..., ClientData]) -> tuple[list[ClientData], Outcome, ExperimentConfig]:
    make = make_client
    clients = [
        make(cid, seed=i, slope=s, days=70)
        for i, (cid, s) in enumerate(zip(IDS, (1.0, 1.1, -0.6, -0.5), strict=True))
    ]
    rng = np.random.default_rng(0)
    base = rng.normal(size=len(SIGNATURE_FEATURES))
    signatures = {
        cid: base * (1 if i < 2 else -1) + rng.normal(0, 0.1, base.size) for i, cid in enumerate(IDS)
    }
    gbm = GBMConfig(rounds=10, min_data_in_leaf=20)
    config = ExperimentConfig(
        seeds=(0, 1),
        fed=FedConfig(rounds=5, local_steps=5, fine_tune_steps=10, mlp=MLPConfig(hidden=(8,), batch_size=64)),
        gbm=gbm,
        cold_start_gbm=gbm,
        n_clusters=2,
        mu_grid=(0.01, 1.0),
        validation_months=1,
        curve_every=2,
        privacy=PrivacyStudy(target_epsilons=(4.0,), noise_multipliers=(1.0,), seeds=(0, 1)),
    )
    return clients, run_experiment(clients, signatures, config), config


def test_experiment_covers_every_method_seed_and_fold(
    experiment: tuple[list[ClientData], Outcome, ExperimentConfig],
) -> None:
    clients, outcome, config = experiment
    assert outcome.clusters == {"fox_edu": 0, "bull_edu": 0, "cockatoo": 1, "eagle": 1}
    assert set(outcome.scores) == set(METHODS)
    assert all(set(outcome.scores[m]) == set(config.seeds) for m in METHODS)
    assert outcome.mu in config.mu_grid
    assert len(outcome.cold_start) == len(clients) * 4
    match = outcome.cold_start_matches["fox_edu"][0]
    assert match["nearest"] == "bull_edu"
    assert match["cluster"] in {0, 1}
    scopes = {(r.strategy, r.cluster) for r in outcome.rounds}
    assert scopes == {("fedavg", None), ("fedprox", None), ("clustered_fedavg", 0), ("clustered_fedavg", 1)}
    assert set(outcome.curves) == {"fedavg", "fedprox", "clustered_fedavg", "central_mlp"}
    final = outcome.curves["clustered_fedavg"][0][config.fed.rounds]
    assert 0 < final < 1000
    assert len(client_records(clients, outcome)) == len(clients)


def test_report_is_strict_json_markdown_and_svg(
    experiment: tuple[list[ClientData], Outcome, ExperimentConfig], tmp_path: Path
) -> None:
    clients, outcome, config = experiment
    summary = results(clients, outcome, config)
    text = json.dumps(summary, allow_nan=False)
    assert json.loads(text)["communication"]["rounds"] == config.fed.rounds
    assert len(summary["dm_tests"]["temporal"]) == 5 * len(clients)
    assert all(0 <= t["p_value"] <= t["p_holm"] <= 1 for t in summary["dm_tests"]["temporal"])
    markdown = results_markdown(summary)
    for name, lag in (("naive_week", 168), ("naive_day", 24)):
        naive = summary["temporal"][name]
        assert set(naive["per_client"]) == {c.id for c in clients}
        assert naive["cv_rmse"]["sd"] == 0.0  # no training, so nothing varies with the seed
        assert summary["naive"][name]["lag_hours"] == lag
        assert 0 < summary["naive"][name]["coverage_pct"] < 100  # the synthetic years have a gap between them
    assert "| Naive: same hour a week earlier |" in markdown
    assert "| Naive: same hour the day before |" in markdown
    assert "Against naive forecasts" in markdown
    assert "Naive: same hour a week earlier" in charts(summary)["fl_temporal.svg"]
    for heading in (
        "## Findings",
        "## Threat model",
        "## Cold start",
        "no differential privacy by default",
        "masked for secure aggregation",
        "leave one site out",
    ):
        assert heading in markdown
    summary["signature_check"] = {
        "cdd18_training_year": {"fox_edu": 900.0, "bull_edu": 2000.0},
        "cdd18_both_years": {"fox_edu": 950.0, "bull_edu": 1900.0},
        "clusters_training_year": [["bull_edu"], ["fox_edu"]],
        "clusters_both_years": [["bull_edu", "fox_edu"]],
        "clusters_changed": True,
    }
    assert "bull_edu's, +100 degree-days" in results_markdown(summary)
    assert "the clusters change to bull_edu; fox_edu (they were bull_edu, fox_edu)" in results_markdown(
        summary
    )
    rendered = charts(summary)
    assert set(rendered) == {"fl_temporal.svg", "fl_convergence.svg", "fl_cold_start.svg"}
    for name, svg in rendered.items():
        ET.fromstring(svg)  # noqa: S314 - well-formed XML check of our own generated SVG
        (tmp_path / name).write_text(svg)
        assert "prefers-color-scheme: dark" in svg


def test_the_run_writes_the_privacy_report_and_the_federation_store(
    experiment: tuple[list[ClientData], Outcome, ExperimentConfig], tmp_path: Path
) -> None:
    clients, outcome, config = experiment
    write_report(clients, outcome, config, tmp_path / "out")
    private = json.loads((tmp_path / "out" / "privacy.json").read_text())
    assert [s["label"] for s in private["settings"]] == ["clip-only", "z1", "eps4"]
    markdown = (tmp_path / "out" / "privacy.md").read_text()
    for part in (
        "## The epsilon table",
        "## What is simulated, and what a deployment adds",
        "Secure aggregation",
    ):
        assert part in markdown
    ET.fromstring((tmp_path / "out" / "fl_privacy.svg").read_text())  # noqa: S314 - our own generated SVG
    build_federation_store(clients, outcome, tmp_path / "federation")
    db = open_store(tmp_path / "federation", read_only=True)
    rows = db.execute(
        "MATCH (m:ModelVersion) WHERE m.round = $r RETURN m.id AS id, m.secagg AS secagg, m.epsilon AS eps",
        {"r": config.fed.rounds},
    ).fetchall()
    db.close()
    by_id = {r["id"]: r for r in rows}
    assert by_id[f"fedavg/v{config.fed.rounds:03d}"]["eps"] is None
    assert by_id[f"dp_fedavg/eps4/v{config.fed.rounds:03d}"]["eps"] == pytest.approx(4.0, abs=1e-3)
    assert not any(m.startswith(("dp_fedavg/z1/", "dp_fedavg/clip-only/")) for m in by_id)  # report only
    assert all(r["secagg"] for r in rows)


def test_cold_start_leaves_out_whole_sites(
    make_client: Callable[..., ClientData], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fox's two clients are held out together: no training call of a fold sees either of them,
    in the experiment's cold start or in the privacy study's."""
    ids = ("fox_edu", "fox_other", "bull_edu", "cockatoo")
    sites = {"fox_edu": "Fox", "fox_other": "Fox", "bull_edu": "Bull", "cockatoo": "Cockatoo"}
    clients = [make_client(cid, seed=i, days=40) for i, cid in enumerate(ids)]
    rng = np.random.default_rng(1)
    signatures = {cid: rng.normal(size=len(SIGNATURE_FEATURES)) for cid in ids}
    held: dict[str, frozenset[str]] = {"now": frozenset()}
    calls: list[tuple[frozenset[str], frozenset[str]]] = []
    original_fit = Standardiser.fit.__func__  # type: ignore[attr-defined]

    def spy_fit(cls: type[Standardiser], sigs: list[Any]) -> Standardiser:
        held["now"] = frozenset(i for i in ids if not any(np.array_equal(signatures[i], s) for s in sigs))
        return original_fit(cls, sigs)

    def spy(module: Any, name: str) -> None:
        original = getattr(module, name)

        def call(members: Any, *args: Any, **kwargs: Any) -> Any:
            calls.append((held["now"], frozenset(c.id for c in members)))
            return original(members, *args, **kwargs)

        monkeypatch.setattr(module, name, call)

    monkeypatch.setattr(Standardiser, "fit", classmethod(spy_fit))
    for name in ("run_federated", "run_centralised", "fit_gbm"):
        spy(fed_experiment, name)
    gbm = GBMConfig(rounds=5, min_data_in_leaf=20)
    config = ExperimentConfig(
        seeds=(0,),
        fed=FedConfig(rounds=2, local_steps=2, fine_tune_steps=2, mlp=MLPConfig(hidden=(4,), batch_size=32)),
        gbm=gbm,
        cold_start_gbm=gbm,
        n_clusters=2,
        mu_grid=(0.1,),
        validation_months=1,
        privacy=None,
    )
    outcome = run_experiment(clients, signatures, config)
    folds = {h for h, _ in calls if h}
    assert folds == {frozenset({"fox_edu", "fox_other"}), frozenset({"bull_edu"}), frozenset({"cockatoo"})}
    assert all(not (h & used) for h, used in calls)
    assert {c.split(":")[0] for c in outcome.cold_start} == set(ids)

    study_calls: list[frozenset[str]] = []
    original = fed_privacy.run_federated

    def study_call(members: Any, *args: Any, **kwargs: Any) -> Any:
        study_calls.append(frozenset(c.id for c in members))
        return original(members, *args, **kwargs)

    monkeypatch.setattr(fed_privacy, "run_federated", study_call)
    run_privacy_study(clients, config.fed, PrivacyStudy(target_epsilons=(), noise_multipliers=(), seeds=(0,)))
    everyone = frozenset(ids)
    allowed = {everyone} | {everyone - {c for c in ids if sites[c] == s} for s in set(sites.values())}
    assert set(study_calls) == allowed
