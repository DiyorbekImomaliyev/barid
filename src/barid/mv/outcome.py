"""Record a verified saving in the judgment ledger: ``(Intervention)-[:VERIFIED_BY]->(Outcome)``.

The Outcome node is what closes the loop from an agent's judgment to reality, so it carries
the whole evidence trail: the saving and its interval, the baseline's Guideline 14 fitness
and the method. ``simulated`` is mandatory, so a number from the simulated Doha campus can
never be read later as a metered one.
"""

from __future__ import annotations

from typing import Any

import relate

from barid.mv.savings import SavingsResult
from barid.schema import Label, Rel

__all__ = ["record_outcome"]

_OUTCOME_FIELDS = (
    "saved_kwh",
    "saved_pct",
    "baseline_kwh",
    "actual_kwh",
    "ci_low",
    "ci_high",
    "confidence",
    "fsu",
    "fsu_68",
    "meets_g14_fsu",
    "cv_rmse",
    "nmbe",
    "r2",
    "n_baseline",
    "n_reporting",
    "n_params",
    "rho",
    "method",
)

_RECORD = (
    f"MATCH (i:{Label.INTERVENTION} {{id: $intervention}}) "
    f"MERGE (o:{Label.OUTCOME} {{id: $outcome}}) "
    "SET o += $props "
    f"MERGE (i)-[:{Rel.VERIFIED_BY}]->(o) "
    "RETURN o.id AS id"
)


def record_outcome(
    db: relate.Connection,
    intervention_id: str,
    result: SavingsResult,
    *,
    simulated: bool,
    outcome_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    """Write (or update) the Outcome of ``intervention_id``. Idempotent; returns the Outcome id.

    Raises ``LookupError`` when the intervention is not in the store: an outcome without
    the intervention it verifies would be an orphan claim.
    """
    props = {name: value for name, value in result.as_properties().items() if name in _OUTCOME_FIELDS}
    props["simulated"] = simulated
    props.update(extra or {})
    target = outcome_id or f"{intervention_id}-outcome"
    rows = db.execute(
        _RECORD, {"intervention": intervention_id, "outcome": target, "props": props}
    ).fetchall()
    if not rows:
        msg = f"intervention {intervention_id!r} not found; create it before recording its outcome"
        raise LookupError(msg)
    return str(rows[0]["id"])
