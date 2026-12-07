# ADR 0001: One Relate store per building

**Status:** Superseded by [ADR 0010](0010-one-store-per-site-plus-portfolio.md)

## Context

Building operators treat their meter data as confidential. A district cooling operator
serves many customers, and a portfolio owner may run buildings for different tenants. Any
design that puts several buildings' readings in one database relies on query discipline to
keep them apart.

Relate holds one graph per store and has no cross-store query: a statement runs against the
store it was opened on and cannot name another. That is usually a limitation. Here it is the
property we want.

## Decision

Each building, or each client's group of buildings, gets its own store. The simulated Doha
campus is one store (`qa-doh-campus`) because one owner runs all four buildings. Each of the
seven federated-learning clients drawn from Building Data Genome 2 is its own store
(`bdg2-<client>`), and no store holds another client's data.

What crosses the boundary is limited and explicit:

* The federation store (`federation`) holds provenance only: clients with their standardised
  signature vectors, rounds, model versions and lineage. Metrics are properties; weights stay
  outside the graph, identified by their SHA-256 (`barid.federated.federation`).
* Model updates travel between clients and the aggregator in process memory during
  `barid federated run`. They never enter a building store.

## Consequences

* The privacy boundary is enforced by the database, not by convention. A query run on one
  client's store cannot read another's.
* Anything that needs several buildings at once (federated training, the cold-start
  experiment, cross-client similarity) is written in Python over several connections, or
  reads the federation store.
* The agent is pointed at exactly one store per session, so it can only reason about the
  building it was given.
* Data locality is the only privacy property Barid claims. There is no differential privacy
  and no secure aggregation ([reports/fl/results.md](../../reports/fl/results.md), threat
  model section).
* Vector and full-text search in Relate scan every entry. One store per building keeps each
  scan at one building's size.

## Confirmation

Superseded by [ADR 0010](0010-one-store-per-site-plus-portfolio.md): the campus has four buildings
on one plant, so the store boundary became the site, not the building. The record above is kept as
history. What still holds, that training never moves readings between stores, is confirmed by
`tests/federated/test_federated_store.py::test_federation_store_answers_provenance_questions`.
