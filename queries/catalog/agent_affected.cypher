// ---
// id: agent_affected
// title: What a unit or finding affects downstream, and what serves it upstream
// description: >
//   Walks the cooling graph from one node in both directions, along the chilled water and the
//   air: BUFFERS, SUPPLIES_ETS, SERVES_BUILDING, CHW_SUPPLIES, HAS_PART, FEEDS, SERVES and
//   HAS_ROOM, up to six hops. Downstream it reaches everything the node feeds (ETS, riser, AHU,
//   FCU, fresh-air unit, VAV, zone, room, and the building an ETS serves); upstream, the same
//   relationships walked backwards, everything that serves it, up to the plant and its storage.
//   For a finding the walk starts at the equipment or zone the finding is ON. From a timetable
//   it goes down to the units that follow it in the window (FOLLOWS_SCHEDULE, by its dates) and
//   on from them to what they feed. Each room reached
//   carries who uses it in the window: courses timetabled there on a weekday the window holds
//   (summer courses only if a summer term overlaps it, others only if a regular term does),
//   events booked there, and rented guest stays that overlap it (stay ids only, never a guest).
//   Each node comes once, at its shortest distance, with the node it is reached from, so the
//   rows draw as a tree: start first, then upstream, then downstream, nearest first, and every
//   row's via is an earlier row. When the walk reaches more than limit nodes the farthest are
//   left out; reached says how many there were. Use it for "if this unit fails, which rooms and
//   people feel it", "what serves this room" and "which rooms run to this timetable";
//   agent_expected_use gives the hours.
// params:
//   id:
//     type: string
//     example: ETS-ADM
//     description: Id of the equipment, zone, room, building, timetable or finding to start from.
//   since:
//     type: date
//     example: '2025-03-01'
//     description: First local date of the window (YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-03-07'
//     description: Last local date of the window (YYYY-MM-DD).
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rows to return.
// returns:
//   direction: start (the node the walk starts at), upstream or downstream.
//   id: The node's id.
//   label: Its kind (CoolingPlant, ETS, AHU, FCU, MAU, VAV, Zone, Room, GuestRoom, Building, ...).
//   name: Its name, or null.
//   depth: Hops from the start (0 for the start).
//   via: The node it is reached from on a shortest walk (the lowest id among ties), or null.
//   classes: Course ids timetabled in the room in the window, at most 20.
//   bookings: Event ids booked in the room in the window, at most 20.
//   stays: RoomStay ids of rented stays in the room in the window, at most 20.
//   reached: How many nodes the walk reached, the start included (the same on every row).
// ---
MATCH (x:Addressable {id: $id})
OPTIONAL MATCH (x)-[:ON]->(target)
WITH CASE WHEN target IS NULL THEN x ELSE target END AS origin, date($since) AS ws, date($until) AS we
WITH origin, ws, we,
     [i IN range(0, CASE WHEN duration.inDays(ws, we).days > 6 THEN 6 ELSE duration.inDays(ws, we).days END)
      | (ws + duration({days: i})).dayOfWeek] AS dows,
     COLLECT {
       MATCH (t:Event {kind: 'academic_term'}) WHERE t.first_day <= we AND t.last_day >= ws
       RETURN DISTINCT t.term_kind AS k ORDER BY k LIMIT 10
     } AS terms,
     COLLECT {
       MATCH (origin) ((a)<-[:BUFFERS|SUPPLIES_ETS|SERVES_BUILDING|CHW_SUPPLIES|HAS_PART|FEEDS|SERVES|HAS_ROOM]-()){1,6} (n)
       WITH n, min([size(a), a[-1].id]) AS best
       RETURN {n: n, side: 1, depth: best[0], via: best[1]} AS r LIMIT 2000
     } + COLLECT {
       MATCH (origin) ((a)-[:BUFFERS|SUPPLIES_ETS|SERVES_BUILDING|CHW_SUPPLIES|HAS_PART|FEEDS|SERVES|HAS_ROOM]->()){1,6} (n)
       WITH n, min([size(a), a[-1].id]) AS best
       RETURN {n: n, side: 2, depth: best[0], via: best[1]} AS r LIMIT 2000
     } + COLLECT {
       MATCH (origin)<-[f:FOLLOWS_SCHEDULE]-(unit)
       WHERE coalesce(f.from, ws) <= we AND coalesce(f.until, we) >= ws
       MATCH (unit) ((a)-[:BUFFERS|SUPPLIES_ETS|SERVES_BUILDING|CHW_SUPPLIES|HAS_PART|FEEDS|SERVES|HAS_ROOM]->()){0,5} (n)
       WITH n, min([size(a) + 1, CASE WHEN size(a) = 0 THEN origin.id ELSE a[-1].id END]) AS best
       RETURN {n: n, side: 2, depth: best[0], via: best[1]} AS r LIMIT 2000
     } AS walked
UNWIND [{n: origin, side: 0, depth: 0, via: null}] + walked AS r
WITH ws, we, dows, terms, size(walked) + 1 AS reached, r
ORDER BY r.side, r.depth, r.n.id
LIMIT $limit
WITH ws, we, dows, terms, reached, r.n AS n, r.side AS side, r.depth AS depth, r.via AS via
RETURN CASE side WHEN 0 THEN 'start' WHEN 1 THEN 'upstream' ELSE 'downstream' END AS direction,
       n.id AS id,
       n.primary_label AS label,
       n.name AS name,
       depth,
       via,
       CASE WHEN n:Room THEN COLLECT {
         MATCH (n)<-[s:SCHEDULED_IN]-(c)
         WHERE s.dow IN dows
           AND (c.summer IS NULL OR CASE WHEN c.summer THEN 'summer' ELSE 'regular' END IN terms)
         RETURN DISTINCT c.id AS v ORDER BY v LIMIT 20
       } ELSE [] END AS classes,
       CASE WHEN n:Room THEN COLLECT {
         MATCH (n)<-[:BOOKS]-(e) WHERE e.first_day <= we AND e.last_day >= ws
         RETURN e.id AS v ORDER BY v LIMIT 20
       } ELSE [] END AS bookings,
       CASE WHEN n:GuestRoom THEN COLLECT {
         MATCH (n)<-[:IN_ROOM]-(s) WHERE s.status = 'rented' AND s.arrive <= we AND s.depart >= ws
         RETURN s.id AS v ORDER BY v LIMIT 20
       } ELSE [] END AS stays,
       reached
ORDER BY side, depth, id
LIMIT $limit
