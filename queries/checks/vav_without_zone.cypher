// ---
// id: check_vav_without_zone
// title: Every VAV box serves at least one zone
// description: >
//   A terminal unit that serves no zone means the Brick import lost a brick:feeds edge, so
//   root-cause traversals would silently miss every space downstream of it.
//   Returns violations; zero rows means pass.
// ---
MATCH (v:VAV)
WHERE NOT EXISTS { MATCH (v)-[:SERVES]->(:Zone) }
RETURN v.id AS vav
LIMIT 100
