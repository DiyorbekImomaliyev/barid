"""Store builders for the registry: ``bdg2-<client>`` and ``federation``.

Each builder takes the registry's build context (``store_id``, ``work_dir``, ``data_dir``)
and returns node counts. The federation store records seed 0 of the experiment; building
it reuses the outcome cached by ``barid federated run`` when there is one, and otherwise
runs the experiment (about an hour on a laptop).
"""

from __future__ import annotations

import pickle
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from barid.federated.bdg2 import CLIENTS, ZENODO_VARIANT, Bdg2, require_zenodo
from barid.federated.dataset import build_client_data
from barid.federated.experiment import ExperimentConfig, Outcome, run_experiment
from barid.federated.signature import read_signature
from barid.federated.stores import build_client_store
from barid.store import open_store

__all__ = [
    "build_bdg2_bull_edu",
    "build_bdg2_bull_other",
    "build_bdg2_cockatoo",
    "build_bdg2_eagle",
    "build_bdg2_fox_edu",
    "build_bdg2_fox_other",
    "build_bdg2_panther",
    "build_federation",
]


class Context(Protocol):
    """The part of ``barid.stores.registry.BuildContext`` these builders use."""

    @property
    def work_dir(self) -> Path: ...

    @property
    def data_dir(self) -> Path: ...


def _counts(path: Path) -> dict[str, int]:
    db = open_store(path, read_only=True)
    try:
        rows = db.execute("MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS n").fetchall()
    finally:
        db.close()
    return {str(r["label"]): int(r["n"]) for r in rows}


def _client_builder(client_id: str) -> Callable[[Context], Mapping[str, int]]:
    spec = next(c for c in CLIENTS if c.id == client_id)

    def build(ctx: Context) -> Mapping[str, int]:
        build_client_store(Bdg2(ctx.data_dir / "D001_bdg2"), spec, ctx.work_dir)
        return _counts(ctx.work_dir)

    build.__name__ = f"build_bdg2_{client_id}"
    build.__doc__ = f"Build the bdg2-{client_id} client store."
    return build


build_bdg2_fox_edu = _client_builder("fox_edu")
build_bdg2_fox_other = _client_builder("fox_other")
build_bdg2_bull_edu = _client_builder("bull_edu")
build_bdg2_bull_other = _client_builder("bull_other")
build_bdg2_panther = _client_builder("panther")
build_bdg2_cockatoo = _client_builder("cockatoo")
build_bdg2_eagle = _client_builder("eagle")


def build_federation(ctx: Context) -> Mapping[str, int]:
    """Build the federation store from the cached experiment outcome (or run the experiment)."""
    from barid.federated.cli import OUTCOME, build_federation_store  # noqa: PLC0415 - avoids an import cycle

    data = Bdg2(ctx.data_dir / "D001_bdg2")
    clients = [build_client_data(data, spec) for spec in CLIENTS]
    require_zenodo(data.root)
    outcome: object = None
    if OUTCOME.exists():
        with OUTCOME.open("rb") as handle:
            _, outcome = pickle.load(handle)  # noqa: S301 - our own cache, written by `barid federated run`
        if getattr(outcome, "data_variant", "") != ZENODO_VARIANT:
            outcome = None  # computed on other BDG2 data: recompute rather than commit it
    if outcome is None:
        signatures = {}
        for spec in CLIENTS:
            client_store = ctx.work_dir.parent / f"bdg2-{spec.id}"
            if not client_store.exists():
                build_client_store(data, spec, client_store)
            signatures[spec.id] = read_signature(client_store)
        outcome = run_experiment(clients, signatures, ExperimentConfig())
        outcome.data_variant = ZENODO_VARIANT
    if not isinstance(outcome, Outcome):
        msg = f"unexpected cached outcome type {type(outcome).__name__}"
        raise TypeError(msg)
    build_federation_store(clients, outcome, ctx.work_dir)
    return _counts(ctx.work_dir)
