// ---
// id: agent_observability
// title: Whether the store can observe each of these entities
// description: >
//   For the evaluation's observable recall: one row per distinct id, saying whether a node has
//   that id, how many Points measure it (POINT_OF), how many Meters meter it (METERS) and, for
//   an intervention, whether M&V verified it by an Outcome MEASURED_ON a meter in the store. An
//   entity with none of these leaves no measurement a rule or the agent could read, only its
//   place in the topology. Each id is one index seek on the shared Addressable label.
// audience: harness
// params:
//   ids: List of entity ids.
// returns:
//   id: The id looked up.
//   exists: True when a node has this id (the bundle's provenance node aside).
//   label: Primary label of that node, or null.
//   points: Points measuring it.
//   meters: Meters metering it.
//   verified_on_meter: True when an Outcome on a meter in the store verifies it.
// ---
UNWIND $ids AS id
WITH DISTINCT id
OPTIONAL MATCH (n:Addressable {id: id})
RETURN id,
       n IS NOT NULL AS exists,
       n.primary_label AS label,
       CASE WHEN n IS NULL THEN 0 ELSE COUNT { MATCH (:Point)-[:POINT_OF]->(n) } END AS points,
       CASE WHEN n IS NULL THEN 0 ELSE COUNT { MATCH (:Meter)-[:METERS]->(n) } END AS meters,
       n IS NOT NULL AND EXISTS { MATCH (n)-[:VERIFIED_BY]->(:Outcome)-[:MEASURED_ON]->(:Meter) }
         AS verified_on_meter
ORDER BY id
LIMIT 1000
