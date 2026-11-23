"""Package the LBNL single-duct AHU as a Relate store, with the evaluation's faults in it.

The bundle holds the topology and point metadata from the dataset's Brick model, the rule
catalogue as ``Rule`` nodes, and every fault case the rules raised on each scored scenario
file as ``Fault`` nodes tagged with that scenario. The one-minute series stay out of the
graph (ADR-002): a ``Point`` names its column in the dataset through ``stream_id``.
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from barid.fdd.engine import fault_records
from barid.fdd.evaluate import LbnlEvaluation, evaluate_lbnl
from barid.fdd.lbnl import SDAHU_DIR, build_lbnl_graph, ttl_text
from barid.fdd.writer import write_run
from barid.store import clone, open_store

if TYPE_CHECKING:
    from barid.stores.registry import BuildContext

__all__ = ["LBNL_STORE_ID", "build_from_context", "build_lbnl_store", "write_lbnl_store"]

LBNL_STORE_ID = "lbnl-ahu"
DATASET = ("D004_lbnl_fdd", "sdahu")
"""Where the SDAHU files sit under the downloaded-data folder."""


def write_lbnl_store(
    work: Path,
    *,
    evaluation: LbnlEvaluation | None = None,
    data_dir: Path = SDAHU_DIR,
) -> dict[str, int]:
    """Write the LBNL graph and the evaluation's faults into the folder store at ``work``.

    ``evaluation`` saves re-running the rules when the caller has just evaluated them; only
    its ``all_points`` runs are written. Returns how many points and faults went in.
    """
    evaluation = evaluation or evaluate_lbnl(data_dir, variants=("all_points",))
    db = open_store(work)
    counts = build_lbnl_graph(db, ttl_text(data_dir))
    faults = 0
    for run in evaluation.runs["all_points"]:
        key = run.scenario.key
        records = fault_records(run.result, evaluation.config, scenario=key)
        faults += write_run(db, run.result, records, evaluation.config, scenario=key)["faults"]
    db.close()
    return {"points": counts["points"], "faults": faults}


def build_lbnl_store(
    path: Path,
    *,
    evaluation: LbnlEvaluation | None = None,
    data_dir: Path = SDAHU_DIR,
) -> dict[str, int]:
    """Build the store in a scratch folder and clone it to ``path`` (a compacted ``.rl`` bundle)."""
    with tempfile.TemporaryDirectory(prefix="barid-lbnl-") as scratch:
        work = Path(scratch) / LBNL_STORE_ID
        counts = write_lbnl_store(work, evaluation=evaluation, data_dir=data_dir)
        clone(work, path, overwrite=True)
    return counts


def build_from_context(ctx: BuildContext) -> Mapping[str, int]:
    """The store registry's builder: the same store, from ``ctx.data_dir`` into ``ctx.work_dir``."""
    data_dir = ctx.data_dir.joinpath(*DATASET)
    if not data_dir.exists():
        msg = f"LBNL SDAHU files not found under {data_dir}; download dataset D004 first"
        raise FileNotFoundError(msg)
    return write_lbnl_store(ctx.work_dir, data_dir=data_dir)
