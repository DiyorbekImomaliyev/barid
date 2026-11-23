"""Package the LBNL single-duct AHU as a Relate store, with the evaluation's faults in it.

The bundle holds the topology and point metadata from the dataset's Brick model, the rule
catalogue as ``Rule`` nodes, and every fault case the rules raised on each scored scenario
file as ``Fault`` nodes tagged with that scenario. The one-minute series stay out of the
graph (ADR-002): a ``Point`` names its column in the dataset through ``stream_id``.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from barid.fdd.engine import fault_records
from barid.fdd.evaluate import LbnlEvaluation, evaluate_lbnl
from barid.fdd.lbnl import SDAHU_DIR, build_lbnl_graph, ttl_text
from barid.fdd.writer import write_run
from barid.store import clone, open_store

__all__ = ["LBNL_STORE_ID", "build_lbnl_store"]

LBNL_STORE_ID = "lbnl-ahu"


def build_lbnl_store(
    path: Path,
    *,
    evaluation: LbnlEvaluation | None = None,
    data_dir: Path = SDAHU_DIR,
) -> dict[str, int]:
    """Build the store in a scratch folder and clone it to ``path`` (a compacted ``.rl`` bundle).

    ``evaluation`` saves re-running the rules when the caller has just evaluated them; only
    its ``all_points`` runs are written. Returns how many points and faults went in.
    """
    evaluation = evaluation or evaluate_lbnl(data_dir, variants=("all_points",))
    with tempfile.TemporaryDirectory(prefix="barid-lbnl-") as scratch:
        work = Path(scratch) / LBNL_STORE_ID
        db = open_store(work)
        counts = build_lbnl_graph(db, ttl_text(data_dir))
        faults = 0
        for run in evaluation.runs["all_points"]:
            key = run.scenario.key
            records = fault_records(run.result, evaluation.config, scenario=key)
            faults += write_run(db, run.result, records, evaluation.config, scenario=key)["faults"]
        db.close()
        clone(work, path, overwrite=True)
    return {"points": counts["points"], "faults": faults}
