// ---
// id: agent_entity_lookup
// title: Which of these ids exist in the store, and as what
// description: >
//   The hallucination check of the agent evaluation: every id a diagnosis cites is looked up
//   here, and an id with no node is counted as invented. The bundle's provenance node is
//   not part of the twin, so its id does not count. Returns one row per distinct id.
// audience: harness
// params:
//   ids: List of entity ids.
// returns:
//   id: The id looked up.
//   exists: True when a node has this id.
//   label: Label of that node, or null.
// ---
UNWIND $ids AS id
WITH DISTINCT id
OPTIONAL MATCH (n {id: id}) WHERE NOT n:Bundle
WITH id, head(collect(n)) AS n
RETURN id, n IS NOT NULL AS exists, labels(n)[0] AS label
ORDER BY id
LIMIT 1000
