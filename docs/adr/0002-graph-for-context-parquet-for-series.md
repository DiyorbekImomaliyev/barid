# ADR 0002: The graph holds context, Parquet holds the raw series

**Status:** Accepted

## Context

A building produces readings every few minutes from every point and meter. The simulated
campus alone has about 2.1 million hourly readings over two years (`points.parquet`,
`meters.parquet` and `weather.parquet` under `stores/timeseries/qa-doh-campus/`). Its graph,
by contrast, has 4,459 nodes.

`relate --load` reads a whole bundle into memory, and the explorer loads its graph into the
browser. Readings as nodes would make the graph hundreds of times larger, slow every
traversal, and add nothing a column store does not do better. What the fault rules and M&V
need from the graph is *context*: which point belongs to which equipment, which zone a unit
serves, whether a room was timetabled, what day type a date is.

## Decision

Raw series never become nodes.

* **In the graph:** topology, points and meters (each with a `stream_id` that names its
  column in Parquet), timetables, operating schedules, calendar events, and one aggregate per
  meter per day: a `DayProfile` holding the day's total and its 24-hour shape as a
  `VECTOR<FLOAT32>(24)`. Faults, judgments, interventions and M&V outcomes are graph nodes too.
* **In Parquet:** the hourly series, in long form (`timestamp`, `stream_id`, `value`), beside
  each store.

A fault rule is therefore two parts (`barid.fdd`): a Cypher binding query that finds the
equipment and its points through the graph, and a pandas condition that judges the bound
series. The result goes back into the graph as Fault nodes linked to the rule, the equipment
and the symptomatic zones.

## Consequences

* The graph stays small enough to ship as one file and to load in a browser.
* Vector search over `DayProfile.shape` compares days by the shape of their load, not their
  size. A 24-dimensional vector per meter-day is the resolution at which behaviour is
  compared.
* Any analysis that needs hourly values reads Parquet. The agent cannot; it sees daily
  aggregates and hourly profiles only through catalogue queries over `DayProfile`.
* The committed campus streams make the campus store rebuildable from the repository alone.

## Confirmation

* `tests/fdd/test_series.py::test_parquet_source_pivots_long_files`: series are read from long
  Parquet files, not from the graph.
* `tests/fdd/test_binding.py::test_bindings_on_the_fixture_campus` and
  `tests/fdd/test_binding.py::test_stream_units_come_from_the_graph`: rules find their points and
  units through the graph.
