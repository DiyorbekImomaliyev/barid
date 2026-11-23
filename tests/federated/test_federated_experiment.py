"""The whole experiment, report and charts on tiny synthetic clients."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from barid.federated.dataset import ClientData
from barid.federated.experiment import METHODS, ExperimentConfig, Outcome, client_records, run_experiment
from barid.federated.gbm import GBMConfig
from barid.federated.model import MLPConfig
from barid.federated.report import charts, results, results_markdown
from barid.federated.signature import SIGNATURE_FEATURES
from barid.federated.strategies import FedConfig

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
    for heading in (
        "## Findings",
        "## Threat model",
        "## Cold start",
        "no differential privacy",
        "no secure aggregation",
    ):
        assert heading in markdown
    rendered = charts(summary)
    assert set(rendered) == {"fl_temporal.svg", "fl_convergence.svg", "fl_cold_start.svg"}
    for name, svg in rendered.items():
        ET.fromstring(svg)  # noqa: S314 - well-formed XML check of our own generated SVG
        (tmp_path / name).write_text(svg)
        assert "prefers-color-scheme: dark" in svg
