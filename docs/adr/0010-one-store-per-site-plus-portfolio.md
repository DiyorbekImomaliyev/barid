---
status: accepted
date: 2026-12-07
decision-makers: Barid maintainers
---
# ADR 0010: One store per site, plus a portfolio store of aggregates

Supersedes [ADR 0001](0001-one-store-per-building.md), which stays as history.

## Context and problem statement

ADR 0001 put one building in one store. The campus has four buildings on one cooling plant and
one energy transfer station loop, and every "why" path crosses building lines (plant, transfer
station, building, zone). Relate has no cross-store query, so a store per building cuts those
paths. An owner of several sites still wants one view across them, and one graph they can share
with Neo4j.

## Considered options

1. One store per building.
2. One store per site (one owner), plus a portfolio store that holds aggregates only.
3. One store for everything, with access rules in the queries.

## Decision outcome

Chosen option: 2, because the privacy boundary is the owner, one owner runs one site, and the
plant-to-room paths stay whole.

* Site stores: `qa-doh-campus`, its 2025 snapshot `qa-doh-campus-2025`, and `qa-doh-hotel`.
* `qa-doh-portfolio` is built from the committed site stores, opened read-only, after them in the
  registry's build order. It has its own graph type
  ([`portfolio_graph_type.cypher`](../../src/barid/schema/portfolio_graph_type.cypher)): sites,
  buildings, plants and transfer stations, rules and the causes they diagnose, months, site-wide
  events, measured outcomes as `MeasuredOutcome`, and one `SiteStore` per site it read. Counts and
  kWh sit on relationships (`FLAGGED_BY`, `USED`). It reuses the site stores' property types.
* It never holds floors, zones, rooms, equipment, points, meters, day profiles, stays, findings,
  cards, notes or the ledger.
* Only the portfolio is pushed to Neo4j Aura (`barid stores push`, through `relate push`, read
  back with `relate pull` and compared).

### Consequences

* Good, because every "why" query runs inside one store.
* Good, because a leak of the portfolio reveals monthly totals and rule tallies, not rooms or
  guests.
* Bad, because the portfolio must be rebuilt after any site store changes, and `make reproduce`
  rebuilds only the site stores.

### Confirmation

* Checks `portfolio_aggregates_only`, `portfolio_links_back` and `portfolio_tallies` run on every
  committed store in CI (`barid check-stores`).
* `tests/stores/test_portfolio.py::test_it_holds_only_building_level_labels`,
  `tests/stores/test_portfolio.py::test_no_reading_or_guest_field_is_in_it` and
  `tests/stores/test_portfolio.py::test_a_property_has_the_type_the_site_stores_give_it` hold the
  committed portfolio to the decision.
* `tests/stores/test_portfolio.py::test_the_portfolio_is_built_after_the_sites_it_adds_up` keeps the
  build order.
* `tests/stores/test_push.py::test_a_push_lands_reads_back_equal_and_is_recorded` runs the push
  against a local stand-in; no CI job pushes to Aura. One real push is recorded in
  [`push.md`](../../reports/portfolio/push.md): 116 nodes and 376 relationships, read back equal.

## More information

[Data model: the portfolio store](../data-model.md#the-portfolio-store).
