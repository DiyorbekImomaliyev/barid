// ---
// id: check_addressable_missing
// title: Every node with an id is Addressable, and no two share an id
// description: >
//   Every id lookup (the agent's entity check, the trace, the web's links) seeks the shared
//   Addressable label by id, so a node without it cannot be found and two nodes with one id
//   would make a lookup ambiguous. Only the bundle's provenance node and the search entries
//   are left out: they describe the twin rather than belong to it, and a search hit is the
//   node its entry describes. The graph type keys Addressable by id, so the second case can only
//   reach a store that was written without the graph type. Returns violations; zero rows
//   means pass.
// returns:
//   node: The id.
//   label: The node's primary label (null for a shared id).
//   problem: What is wrong.
// ---
MATCH (n)
WHERE n.id IS NOT NULL AND NOT n:Addressable AND NOT n:Bundle AND NOT n:SearchEntry
RETURN n.id AS node, n.primary_label AS label, 'not Addressable' AS problem
LIMIT 100
UNION ALL
MATCH (n:Addressable)
WITH n.id AS id, count(*) AS nodes
WHERE id IS NULL OR nodes > 1
RETURN id AS node, null AS label,
       CASE WHEN id IS NULL THEN toString(nodes) + ' Addressable nodes without an id'
         ELSE 'shared by ' + toString(nodes) + ' nodes' END AS problem
LIMIT 100
