"""What a portfolio store's browser bundle carries in place of a site's.

A portfolio store (:mod:`barid.stores.portfolio`) adds the site stores up per building. It exports
through the same code, in the same layout and for the same loader as a site's bundle
(:mod:`barid.export.bundle`); the store itself says it is a portfolio (it holds ``SiteStore``
nodes), and this follows from that:

* the manifest's ``schema`` is the portfolio's own graph type (``portfolio_graph_type.cypher``),
  so the browser's copy holds the contract the store holds;
* the catalogue carries only the queries written for a portfolio (``portfolio_*``): the site
  queries ask about zones, meters and cards that a portfolio leaves behind;
* there is no ``commands.json``: nothing writes to a portfolio;
* its title is the one its ``Bundle`` node gives (up to the colon), not its first site's name;
* the manifest's ``built_from`` names each site store the portfolio adds up, with the content
  fingerprint the portfolio build recorded for it (:func:`barid.stores.portfolio.fingerprint`),
  and ``index.json`` lists the bundle with ``"portfolio": true``, beside the sites, not as one.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from typing import Any

import relate

from barid.schema import Label, split_statements
from barid.schema.portfolio import PortfolioLabel, PortfolioRel

__all__ = ["QUERY_PREFIX", "PortfolioBundle", "portfolio_bundle"]

QUERY_PREFIX = "portfolio_"
"""The catalogue queries a portfolio store answers; ``scripts/query_plans.py`` profiles them on it."""

_GRAPH_TYPE = "portfolio_graph_type.cypher"

_TITLE = f"MATCH (b:`{Label.BUNDLE}`) RETURN b.title AS title ORDER BY title LIMIT 1"
_SITE_STORES = (
    f"MATCH (s:`{Label.SITE}`)-[:`{PortfolioRel.DETAILED_IN}`]->(st:`{PortfolioLabel.SITE_STORE}`) "
    "RETURN st.id AS store, s.id AS site, st.title AS title, st.fingerprint AS fingerprint, "
    "st.nodes AS nodes, st.relationships AS relationships, st.schema_version AS schema_version "
    "ORDER BY store LIMIT 100"
)


@dataclass(frozen=True, slots=True)
class PortfolioBundle:
    """How a portfolio's bundle differs from a site's: its schema and the site stores it adds up."""

    title: str | None
    schema: tuple[str, ...]
    built_from: tuple[dict[str, Any], ...]

    @staticmethod
    def answers(query_id: str) -> bool:
        """Whether a catalogue query is one a portfolio store answers."""
        return query_id.startswith(QUERY_PREFIX)


def portfolio_bundle(db: relate.Connection) -> PortfolioBundle | None:
    """The portfolio's schema and sources when ``db`` is a portfolio store; ``None`` for a site store."""
    built_from = tuple(dict(row) for row in db.execute(_SITE_STORES).fetchall())
    if not built_from:
        return None
    text = resources.files("barid.schema").joinpath(_GRAPH_TYPE).read_text("utf-8")
    titles = [str(row["title"]) for row in db.execute(_TITLE).fetchall() if row["title"]]
    # A Bundle title reads "<name>: <what it holds>"; the name is what the explorer lists.
    title = titles[0].split(":", 1)[0].strip() if titles else None
    return PortfolioBundle(title=title, schema=tuple(split_statements(text)), built_from=built_from)
