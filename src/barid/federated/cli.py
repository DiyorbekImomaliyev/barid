"""``barid federated``: build the BDG2 client stores, run the experiment, write the report.

``run`` does everything: client stores (``stores/work/bdg2-<client>``, bundled as
``stores/bdg2-<client>.rl``), graph signatures, the experiment, the federation store
(``stores/work/federation`` -> ``stores/federation.rl``) and ``reports/fl/``. The raw
experiment outcome is cached in ``data/processed/fl/`` (gitignored) so ``report`` can
re-render without retraining.
"""

from __future__ import annotations

import json
import pickle
import shutil
import time
from pathlib import Path
from typing import Annotated, Any

import numpy as np
import typer
from rich.console import Console

from barid.federated.bdg2 import (
    CACHE_DIR,
    CLIENTS,
    PROVENANCE,
    REPO_ROOT,
    ZENODO_VARIANT,
    Bdg2,
    require_zenodo,
)
from barid.federated.dataset import ClientData, build_client_data
from barid.federated.experiment import ExperimentConfig, Outcome, client_records, run_experiment
from barid.federated.federation import ModelRecord, model_id, round_scope, write_federation
from barid.federated.model import fingerprint, n_params
from barid.federated.report import charts, results, results_markdown
from barid.federated.signature import read_signature
from barid.federated.stores import build_client_store
from barid.store import clone, open_store

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()

STORES = REPO_ROOT / "stores"
REPORTS = REPO_ROOT / "reports" / "fl"
OUTCOME = CACHE_DIR.parent / "fl" / "outcome.pkl"
FEDERATION_ID = "bdg2-federation"


def _log(message: str, started: float) -> None:
    console.print(f"[dim]{time.time() - started:6.0f}s[/dim] {message}")


def build_stores(data: Bdg2, stores: Path = STORES, *, bundle: bool = True) -> dict[str, Path]:
    """Build every ``bdg2-<client>`` working store (and its ``.rl`` bundle); return the working paths."""
    paths: dict[str, Path] = {}
    for spec in CLIENTS:
        work = stores / "work" / f"bdg2-{spec.id}"
        if work.exists():
            shutil.rmtree(work)
        summary = build_client_store(data, spec, work)
        if bundle:
            clone(work, stores / f"bdg2-{spec.id}.rl", overwrite=True)
        console.print(f"bdg2-{spec.id}: {summary.meters} meters, {summary.day_profiles} typical-day profiles")
        paths[spec.id] = work
    return paths


def build_federation_store(clients: list[ClientData], outcome: Outcome, path: Path) -> None:
    """Write seed 0's temporal-split provenance: rounds, model versions, deployments, similarity."""
    if path.exists():
        shutil.rmtree(path)
    seed = min(next(iter(outcome.scores.values())))
    final = max(r.round for r in outcome.rounds)
    personalised: list[ModelRecord] = []
    for c in clients:
        weights = outcome.final_models[f"clustered_fedavg/personalised/{c.id}"]
        summary = outcome.scores["clustered_ft"][seed][c.id].summary()
        personalised.append(
            ModelRecord(
                id=f"clustered_fedavg/personalised/{c.id}",
                kind="personalised",
                strategy="clustered_fedavg",
                weights_sha256=fingerprint(weights),
                n_params=n_params(weights),
                derived_from=model_id(round_scope("clustered_fedavg", outcome.clusters[c.id]), final),
                owner=c.id,
                metrics={f"test_{k}": round(v, 3) for k, v in summary.items()},
            )
        )
    metrics: dict[str, dict[str, float]] = {}
    for strategy in ("fedavg", "fedprox"):
        cv = [outcome.scores[strategy][seed][c.id].summary()["cv_rmse"] for c in clients]
        metrics[model_id(strategy, final)] = {"test_cv_rmse_mean_of_clients": round(float(np.mean(cv)), 3)}
    for label in sorted(set(outcome.clusters.values())):
        members = [c for c in clients if outcome.clusters[c.id] == label]
        cv = [outcome.scores["clustered_fedavg"][seed][c.id].summary()["cv_rmse"] for c in members]
        metrics[model_id(round_scope("clustered_fedavg", label), final)] = {
            "test_cv_rmse_mean_of_clients": round(float(np.mean(cv)), 3)
        }
    if outcome.standardiser is None:
        msg = "outcome has no standardiser"
        raise ValueError(msg)
    db = open_store(path)
    try:
        write_federation(
            db,
            federation_id=FEDERATION_ID,
            standardiser=outcome.standardiser,
            n_clusters=len(set(outcome.clusters.values())),
            clients=client_records(clients, outcome),
            rounds=outcome.rounds,
            n_params=outcome.n_params,
            models=personalised,
            metrics=metrics,
            uses={c.id: f"clustered_fedavg/personalised/{c.id}" for c in clients},
            provenance={
                "source": f"Derived from {PROVENANCE.source}",
                "licence": PROVENANCE.licence,
                "data_variant": outcome.data_variant,
            },
        )
    finally:
        db.close()
    arrays: dict[str, Any] = {
        k.replace("/", "__"): np.concatenate([p.ravel() for p in v]).astype(np.float32)
        for k, v in outcome.final_models.items()
    }
    np.savez_compressed(path / "weights.npz", **arrays)


def write_report(clients: list[ClientData], outcome: Outcome, config: ExperimentConfig, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    summary = results(clients, outcome, config)
    (out / "results.json").write_text(json.dumps(summary, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    (out / "results.md").write_text(results_markdown(summary), encoding="utf-8")
    for name, svg in charts(summary).items():
        (out / name).write_text(svg, encoding="utf-8")


@app.command("build-stores")
def build_stores_command(
    stores: Annotated[Path, typer.Option(help="Stores root (working stores go under work/).")] = STORES,
) -> None:
    """Build the seven ``bdg2-<client>`` stores and their ``.rl`` bundles."""
    build_stores(Bdg2(), stores)


def _parse_seeds(text: str) -> tuple[int, ...]:
    return tuple(int(s) for s in text.split(",") if s.strip())


@app.command("run")
def run_command(
    seeds: Annotated[str, typer.Option(help="Comma-separated seeds.")] = "0,1,2,3,4",
    cold_start: Annotated[
        bool, typer.Option("--cold-start/--no-cold-start", help="Leave-one-out runs.")
    ] = True,
    stores: Annotated[Path, typer.Option(help="Stores root.")] = STORES,
    out: Annotated[Path, typer.Option(help="Report folder.")] = REPORTS,
) -> None:
    """Run the whole federated experiment and write stores, report and charts."""
    started = time.time()
    data = Bdg2()
    require_zenodo(data.root)  # reports/fl and stores/federation.rl are committed: CC BY 4.0 data only
    paths = build_stores(data, stores)
    signatures = {cid: read_signature(path) for cid, path in paths.items()}
    clients = [build_client_data(data, spec) for spec in CLIENTS]
    config = ExperimentConfig(seeds=_parse_seeds(seeds), cold_start=cold_start)
    outcome = run_experiment(clients, signatures, config, log=lambda m: _log(m, started))
    outcome.data_variant = ZENODO_VARIANT
    OUTCOME.parent.mkdir(parents=True, exist_ok=True)
    with OUTCOME.open("wb") as handle:
        pickle.dump((config, outcome), handle)
    federation = stores / "work" / "federation"
    build_federation_store(clients, outcome, federation)
    clone(federation, stores / "federation.rl", overwrite=True)
    write_report(clients, outcome, config, out)
    _log(f"wrote {out}/results.{{json,md}}, charts and {stores}/federation.rl", started)


@app.command("report")
def report_command(out: Annotated[Path, typer.Option(help="Report folder.")] = REPORTS) -> None:
    """Re-render the report from the cached outcome of the last ``run`` (no retraining)."""
    if not OUTCOME.exists():
        console.print(f"[red]no cached outcome at {OUTCOME}[/red]; run `barid federated run` first")
        raise typer.Exit(1)
    with OUTCOME.open("rb") as handle:
        config, outcome = pickle.load(handle)  # noqa: S301 - our own cache file, written by `run`
    data = Bdg2()
    clients = [build_client_data(data, spec) for spec in CLIENTS]
    write_report(clients, outcome, config, out)
    console.print(f"wrote {out}/results.{{json,md}} and charts")
