# ADR 0004: A Brick-aligned schema, enforced by Relate's graph type

**Status:** Accepted

## Context

[Brick](https://brickschema.org) is the open ontology for building equipment, points and
spaces, and real building models are published in it (Mortar, the Building TimeSeries
dataset, LBNL's FDD sets). A twin that speaks Brick can take those models in and be read by
people who know Brick.

Brick relationships are generic: `brick:feeds` links a chiller to an AHU, an AHU to a VAV box
and a VAV box to a zone. Relate's graph type (`ALTER CURRENT GRAPH TYPE SET`) allows one
endpoint pair per declared relationship type, so one `FEEDS` type cannot carry all three
hops and still be enforced. Brick also has no class for a district cooling energy transfer
station (ETS), the interface between a building and a district plant in Doha.

## Decision

* **Labels follow Brick classes.** Every equipment, point and space label maps to a Brick
  class in `barid.schema.vocabulary.BRICK_CLASS` (`Zone` is `brick:HVAC_Zone`, `CoolingPlant`
  is `brick:Chilled_Water_Plant`, ...), and Brick-mapped nodes carry a `brick_class`
  property.
* **One relationship type per hop.** Each physical hop gets its own type: `SUPPLIES_ETS`
  (plant to ETS), `CHW_SUPPLIES` (ETS or chiller to AHU or FCU), `FEEDS` (AHU to VAV), `SERVES`
  (VAV or FCU to zone), and `HAS_FLOOR`, `HAS_ZONE`, `HAS_ROOM` for the place hierarchy.
* **The graph type enforces what it can.** `src/barid/schema/graph_type.cypher` declares
  every label with `id IS KEY`, required properties and types, `DayProfile.shape` as
  `VECTOR<FLOAT32>(24) NOT NULL`, and the endpoints of every single-pair relationship type.
  Types with several endpoint pairs (`CHW_SUPPLIES`, `SERVES`, `POINT_OF`, `METERS`, `ON`,
  `ABOUT`, ...) stay undeclared, and the checks in `queries/checks/` verify them on every
  committed bundle.
* **A small `barid:` namespace** (`https://barid.dev/schema#`) covers what Brick lacks:
  `barid:Energy_Transfer_Station`, and the ledger and federation labels.
* **Brick Turtle stays the source of truth for imported models.** `barid.twin.brick` maps a
  Brick 1.2 to 1.5 model (with REC) onto the graph type, choosing the Barid relationship from
  the Brick relationship and the labels at both ends. Entities without a Barid label keep
  their Brick category (`Equipment`, `Location`, `Collection`). The `brick-import` Relate
  extension (`extensions/brick-import/`) loads a mapped model into any store.

The full vocabulary is in [docs/data-model.md](../data-model.md).

## Consequences

* A store rejects a node without its key, a `DayProfile` vector of the wrong size, or a
  declared relationship between the wrong labels at write time.
* Queries name the hop they mean. A blast-radius query lists the hop types it follows
  (`CHW_SUPPLIES|FEEDS|SERVES`) rather than filtering a generic type by label.
* Every Mortar, BTS and LBNL model Barid has mapped imports under the enforced graph type
  ([reports/twin/brick_coverage.md](../../reports/twin/brick_coverage.md)).
* Multi-endpoint types rely on checks rather than the database, so a new builder must pass
  `barid check-stores` before its bundle is committed.

## Confirmation

* `tests/test_schema.py::test_graph_type_rejects_invalid_writes`: the graph type refuses a write
  outside it.
* `tests/test_checks.py::test_each_check_reports_its_defect` and
  `tests/test_checks.py::test_the_ci_gate_runs_32_checks`: each check finds the defect it is for.
* CI job `graph-checks` in [`ci.yml`](../../.github/workflows/ci.yml) runs `barid check-stores` on
  every committed store.
