// ---
// id: agent_meter_subtree
// title: What a meter measures, from the meter down to the units and rooms behind it
// description: >
//   The trace behind an unexplained-energy finding: everything below a meter in the graph,
//   ranked so the likeliest cause is first. A meter measures a building, a cooling plant, or
//   (where per-unit chilled-water meters exist) one air handler. For a building the walk goes
//   to the energy transfer station that serves it and down the chilled-water and air path
//   (ETS, then AHU or FCU, then VAV, zone, room); for a plant it goes to the stations it
//   supplies and down the same path; for an air handler it starts at that unit. The walk is the
//   same with and without per-unit meters. Units with open faults come first, then the shallower
//   ones. Open faults are counted on the unit itself, not on what is below it. Follow with
//   fdd_fault_context for a unit's faults.
// params:
//   meter:
//     type: string
//     description: Meter id.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of units to return.
// returns:
//   meter: The meter asked about.
//   unit: Id of the unit or room below the meter (the metered entity itself is depth 0).
//   label: Its kind (Building, CoolingPlant, ETS, AHU, FCU, VAV, Zone or Room).
//   depth: Hops from the metered entity (the station that serves a building counts as 1).
//   open_faults: Open faults on the unit itself.
//   worst_severity: Highest severity among them, or null.
//   rules: Ids of the rules behind those faults, at most 20.
// ---
MATCH (m:Meter {id: $meter})-[:METERS]->(root)
OPTIONAL MATCH (root)<-[:SERVES_BUILDING]-(serving:ETS)
OPTIONAL MATCH (root)-[:SUPPLIES_ETS]->(supplied:ETS)
WITH root, collect(DISTINCT serving) + collect(DISTINCT supplied) AS stations
UNWIND [root] + stations AS origin
MATCH p = (origin) (()-[:CHW_SUPPLIES|FEEDS|SERVES|HAS_ROOM]->()){0,5} (u)
WITH root, u, min(length(p) + CASE WHEN origin = root THEN 0 ELSE 1 END) AS depth
OPTIONAL MATCH (f:Fault {status: 'open'})-[:ON]->(u)
RETURN $meter AS meter,
       u.id AS unit,
       u.primary_label AS label,
       depth,
       count(f) AS open_faults,
       max(f.severity) AS worst_severity,
       collect(DISTINCT f.rule_id)[..20] AS rules
ORDER BY open_faults DESC, depth, unit
LIMIT $limit
