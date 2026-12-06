"""The portfolio store's vocabulary and schema: aggregates of every site store, nothing finer.

A portfolio store answers questions no single site store can (which rule wastes the most across
the sites, where the same cause repeats, whose fix measured best) from aggregates an owner can
share: sites, buildings, their cooling plants and transfer stations, rules and causes, what the
rules found per building, measured outcomes, electricity by building and month, and the shared
calendar. ``portfolio_graph_type.cypher`` is its contract; it reuses the site stores' labels and
property types wherever a thing is the same thing (a Building is a Building), and adds the few
labels and relationship types only a portfolio needs (below). A measured outcome is the one
exception: the site stores' checks hold every ``Outcome`` to the meter it was measured on, which
a portfolio leaves behind, so the portfolio names it ``MeasuredOutcome``.
"""

from __future__ import annotations

from enum import StrEnum
from importlib import resources
from typing import TYPE_CHECKING

from barid.schema import split_statements
from barid.schema.vocabulary import Label

if TYPE_CHECKING:
    from relate import Connection

__all__ = ["PORTFOLIO_LABELS", "PortfolioLabel", "PortfolioRel", "apply_portfolio_schema"]


class PortfolioLabel(StrEnum):
    """Node labels only a portfolio store has."""

    SITE_STORE = "SiteStore"  # the site store a Site's detail lives in, by its registry id
    CAUSE = "Cause"  # what a rule's findings are diagnosed as (a Fault's ``diagnosis``)
    MONTH = "Month"  # a calendar month, id YYYY-MM
    MEASURED_OUTCOME = "MeasuredOutcome"  # an M&V Outcome as shared: its result, not its meter


class PortfolioRel(StrEnum):
    """Relationship types only a portfolio store has."""

    DETAILED_IN = "DETAILED_IN"  # Site -> SiteStore
    RUNS = "RUNS"  # Site -> Rule: the rules a site's fault detection runs
    DIAGNOSES = "DIAGNOSES"  # Rule -> Cause
    FLAGGED_BY = "FLAGGED_BY"  # Building -> Rule {findings, open_findings, ...}
    USED = "USED"  # Building -> Month {kwh, building_kwh, cooling_kwh, cooling_kwh_th, hours}
    DURING = "DURING"  # Event -> Month: the months an event overlaps
    ADDRESSES = "ADDRESSES"  # Intervention -> Cause: the causes it was applied against


PORTFOLIO_LABELS: frozenset[str] = frozenset(
    {
        Label.BUNDLE,
        Label.ADDRESSABLE,
        Label.SITE,
        Label.BUILDING,
        Label.COOLING_PLANT,
        Label.ETS,
        Label.RULE,
        Label.EVENT,
        Label.INTERVENTION,
        *PortfolioLabel,
    }
)
"""Every label a portfolio store may hold; ``checks/portfolio_aggregates_only`` holds it to them."""

_SCHEMA_FILES = ("portfolio_graph_type.cypher",)


def apply_portfolio_schema(db: Connection) -> int:
    """Apply the portfolio graph type to ``db``. Idempotent; returns the statements executed.

    Its keys back every lookup the portfolio queries make, so it needs no other index.
    """
    executed = 0
    package = resources.files(__package__)
    for name in _SCHEMA_FILES:
        for statement in split_statements(package.joinpath(name).read_text(encoding="utf-8")):
            db.execute(statement).consume()
            executed += 1
    return executed
