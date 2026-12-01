// ---
// id: fdd_room_findings
// title: Findings on guest rooms, with the room, its floor and the card that holds each
// description: >
//   One row per finding on a guest-room zone: the rule and its diagnosis, the finding's status
//   and span, the room, its floor and the inbox card that holds it (RAISED_FOR or COVERS), if
//   any. Given a card, only that card's findings: every room a hotel card groups, through its
//   edges. Given none, every finding on a guest room: what barid.fdd.groups splits into cards
//   by rule, by episode and by what the rooms share (fdd_shared_cause).
// params:
//   card:
//     type: string?
//     example: 'C-guest_room_humidity_high:HTL-Z906:20260925T0200'
//     description: Card id, or null for every finding on a guest room.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of findings to return.
// returns:
//   id: Finding id.
//   rule: Id of the rule that found it.
//   diagnosis: The rule's diagnosis (setback, humidity, interlock).
//   status: open or resolved.
//   first_seen: Start of its first episode, as a zoned date-time.
//   last_seen: End of its last episode, as a zoned date-time.
//   zone: The guest-room zone it is on.
//   room: The room's name.
//   floor: Id of the floor that holds the zone.
//   level: That floor's level.
//   card: Id of the card that holds the finding, or null.
// ---
MATCH (f:Finding)-[:ON]->(z:Zone)-[:HAS_ROOM]->(g:GuestRoom)
WHERE $card IS NULL OR EXISTS { MATCH (:InboxItem {id: $card})-[:RAISED_FOR|COVERS]->(f) }
MATCH (f)-[:DETECTED_BY]->(r:Rule)
MATCH (z)<-[:HAS_ZONE]-(fl:Floor)
RETURN f.id AS id, r.id AS rule, r.diagnosis AS diagnosis, f.status AS status,
       toString(f.first_seen) AS first_seen, toString(f.last_seen) AS last_seen,
       z.id AS zone, g.name AS room, fl.id AS floor, fl.level AS level,
       head(COLLECT { MATCH (c:InboxItem)-[:RAISED_FOR|COVERS]->(f) RETURN c.id ORDER BY c.id LIMIT 1 }) AS card
ORDER BY id
LIMIT $limit
