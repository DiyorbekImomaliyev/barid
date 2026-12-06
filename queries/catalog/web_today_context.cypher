// ---
// id: web_today_context
// title: What Today shows beside each inbox card, its place in words and its work order
// description: >
//   One row per inbox card of the site, in rank order: the building and the floors of the card's
//   zones by name, what the finding is on, and the work order that approval opens or joins, with
//   its status (null while it does not exist yet). The browser joins these rows to agent_inbox by
//   card id, words the card's place with them and colours the floors in the twin.
// params:
//   limit: Maximum number of cards.
// returns:
//   card: Card id.
//   building: The building (id, name), or null for a site-wide card.
//   floors: The floors of the card's zones (id, name), in id order.
//   unit: What the finding is on (id, kind, name), or null.
//   work_order: The work order (id, status); status is null while it does not exist.
// ---
MATCH (c:InboxItem)-[:RAISED_FOR]->(f:Finding)
OPTIONAL MATCH (b:Building {id: c.building})
OPTIONAL MATCH (f)-[:ON]->(unit)
OPTIONAL MATCH (w:Intervention {id: c.work_order})
OPTIONAL MATCH (z:Zone)
WHERE z.id IN coalesce(c.zones, [])
OPTIONAL MATCH (z)<-[:HAS_ZONE]-(fl:Floor)
WITH c, b, unit, w, fl
ORDER BY fl.id
WITH c, b, unit, w, collect(DISTINCT fl {.id, .name}) AS floors
RETURN c.id AS card,
       CASE WHEN b IS NULL THEN null ELSE b {.id, .name} END AS building,
       floors,
       CASE WHEN unit IS NULL THEN null ELSE {id: unit.id, kind: unit.primary_label, name: unit.name} END AS unit,
       {id: c.work_order, status: w.status} AS work_order
ORDER BY c.rank, card
LIMIT $limit
