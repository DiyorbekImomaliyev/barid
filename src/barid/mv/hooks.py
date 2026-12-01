"""M&V's post-build hook, which the store registry names by string.

It verifies every intervention the store holds, read from the graph the earlier hooks wrote
rather than from the scenario: layers talk through the graph, and M&V never imports the
simulator. Each verification runs the same code as ``barid mv verify --store``, so a bundle
holds exactly the outcomes a user running that command would get.
"""

from __future__ import annotations

from barid.mv.cli import verify_command as mv_verify
from barid.paths import BuildContext
from barid.schema import Label, Rel
from barid.store import count_rows, intervention_ids

__all__ = ["verify_campus_interventions"]


def verify_campus_interventions(ctx: BuildContext) -> dict[str, int]:
    """Post-build hook 3: ``barid mv verify --intervention <id> --store <work dir>`` for each one."""
    series = [ctx.timeseries_dir / "meters.parquet", ctx.timeseries_dir / "weather.parquet"]
    truth = ctx.reports_dir / "twin" / "campus_ground_truth.json"
    for intervention in intervention_ids(ctx.work_dir):
        mv_verify(
            intervention=intervention,
            store=ctx.work_dir,
            series=series,
            ground_truth=truth,
            out=ctx.reports_dir / "mv",
        )
    verified = f"MATCH (:{Label.INTERVENTION})-[:{Rel.VERIFIED_BY}]->(o:{Label.OUTCOME}) RETURN count(o) AS n"
    return {"Outcome": count_rows(ctx.work_dir, verified)}
