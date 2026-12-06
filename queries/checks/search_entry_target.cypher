// ---
// id: check_search_entry_target
// title: Every search entry describes one node of the twin
// description: >
//   A search hit is the node its entry DESCRIBES (agent_search), so an entry that describes no
//   node, because the node was deleted after the entries were written, or two nodes would be a
//   hit with no answer or with two. The graph type already holds each DESCRIBES to an
//   Addressable node; barid.agent.search writes and prunes the entries with the store. Returns
//   violations; zero rows means pass.
// returns:
//   entry: The entry's id.
//   nodes: How many nodes it describes.
// ---
MATCH (e:SearchEntry)
WITH e, COUNT { (e)-[:DESCRIBES]->() } AS nodes
WHERE nodes <> 1
RETURN e.id AS entry, nodes
LIMIT 100
