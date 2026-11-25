// ---
// id: agent_observability
// title: Whether the store can observe each of these entities
// description: >
//   For the evaluation's observable recall: one row per distinct id, saying whether a node has
//   that id, how many Points measure it (POINT_OF), how many Meters meter it (METERS) and, for
//   an intervention, whether M&V verified it by an Outcome on a meter in the store. An entity
//   with none of these leaves no measurement a rule or the agent could read, only its place in
//   the topology.
// audience: harness
// params:
//   ids: List of entity ids.
// returns:
//   id: The id looked up.
//   exists: True when a node has this id (the bundle's provenance node aside).
//   label: Label of that node, or null.
//   points: Points measuring it.
//   meters: Meters metering it.
//   verified_on_meter: True when an Outcome on a meter in the store verifies it.
// ---
UNWIND $ids AS id
WITH DISTINCT id
OPTIONAL MATCH (n {id: id}) WHERE NOT n:Bundle
WITH id, head(collect(n)) AS n
RETURN id,
       n IS NOT NULL AS exists,
       labels(n)[0] AS label,
       CASE WHEN n IS NULL THEN 0 ELSE COUNT { MATCH (:Point)-[:POINT_OF]->(n) } END AS points,
       CASE WHEN n IS NULL THEN 0 ELSE COUNT { MATCH (:Meter)-[:METERS]->(n) } END AS meters,
       n IS NOT NULL AND EXISTS {
         MATCH (n)-[:VERIFIED_BY]->(o:Outcome)
         MATCH (m:Meter) WHERE m.id = o.meter
       } AS verified_on_meter
ORDER BY id
LIMIT 1000
