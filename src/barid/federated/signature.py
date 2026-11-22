"""Graph signatures: describe a client by its store's metadata, then cluster on that.

Clustered federated learning usually groups clients by their model updates or losses, which
means sharing more than FedAvg does. Barid groups them by a signature computed with one
catalogue query (``fl_client_signature``) over each client's own store: building-use mix,
floor-area quartiles, cooling degree-days and meter count. No load data enters it, so it can
be shared before any training happens, and a client with no meter history can still get one
to find its nearest cluster (cold start).

The server standardises signatures across the federation (z-scores, so no single feature
dominates the cosine similarity) and clusters them with average-linkage agglomerative
clustering on cosine distance, which is deterministic.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
from scipy.cluster.hierarchy import fcluster, linkage

from barid.catalog import Catalog
from barid.federated.dataset import USE_GROUPS
from barid.store import open_store

__all__ = [
    "SIGNATURE_FEATURES",
    "Standardiser",
    "cluster",
    "cosine_score",
    "read_signature",
    "signature_from_row",
]

F64 = npt.NDArray[np.float64]

REPO_ROOT = Path(__file__).resolve().parents[3]
QUERY_ID = "fl_client_signature"

SIGNATURE_FEATURES: tuple[str, ...] = (
    *(f"use_share:{g}" for g in USE_GROUPS),
    "log_area_p25",
    "log_area_p50",
    "log_area_p75",
    "cdd18_thousands",
    "log_meters",
)


def signature_from_row(row: Mapping[str, object]) -> F64:
    """The raw signature vector from one ``fl_client_signature`` result row."""
    mix = row["use_mix"]
    if not isinstance(mix, list):
        msg = "use_mix must be a list"
        raise TypeError(msg)
    scalars = [row["log_area_p25"], row["log_area_p50"], row["log_area_p75"]]
    values = [float(v) for v in mix] + [float(str(v)) for v in scalars]
    values.append(float(str(row["cdd18"])) / 1000.0)
    values.append(float(np.log10(float(str(row["meters"])))))
    return np.asarray(values, dtype=float)


def read_signature(store: str | Path, catalog: Catalog | None = None) -> F64:
    """Run the signature query read-only against one client store."""
    query = (catalog or Catalog.load(REPO_ROOT / "queries")).get(QUERY_ID)
    db = open_store(store, read_only=True)
    try:
        rows = db.execute(query.statement, {"use_groups": list(USE_GROUPS)}).fetchall()
    finally:
        db.close()
    if not rows:
        msg = f"{store}: no Site with buildings and a weather station; cannot compute a signature"
        raise LookupError(msg)
    return signature_from_row(rows[0])


@dataclass(frozen=True, slots=True)
class Standardiser:
    """Federation-wide z-scores. Published by the server so newcomers standardise identically."""

    mean: F64
    scale: F64

    @classmethod
    def fit(cls, signatures: Sequence[F64]) -> Standardiser:
        stacked = np.vstack(signatures)
        scale = stacked.std(axis=0)
        return cls(mean=stacked.mean(axis=0), scale=np.where(scale > 1e-12, scale, 1.0))

    def __call__(self, signature: F64) -> F64:
        return (signature - self.mean) / self.scale


def cosine_score(a: F64, b: F64) -> float:
    """Cosine similarity rescaled to [0, 1], the convention of Relate's vector search."""
    denominator = float(np.linalg.norm(a) * np.linalg.norm(b))
    cosine = float(a @ b) / denominator if denominator > 0 else 0.0
    return (1.0 + cosine) / 2.0


def cluster(standardised: Mapping[str, F64], n_clusters: int) -> dict[str, int]:
    """Average-linkage clusters on cosine distance, numbered 0.. in order of first member."""
    names = list(standardised)
    if len(names) <= n_clusters:
        return {name: i for i, name in enumerate(names)}
    matrix = np.vstack([standardised[n] for n in names])
    labels = fcluster(linkage(matrix, method="average", metric="cosine"), t=n_clusters, criterion="maxclust")
    order: dict[int, int] = {}
    for label in labels:
        order.setdefault(int(label), len(order))
    return {name: order[int(label)] for name, label in zip(names, labels, strict=True)}
