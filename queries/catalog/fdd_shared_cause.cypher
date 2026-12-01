// ---
// id: fdd_shared_cause
// title: What the rooms of some guest-room findings share, and how much of it shows the fault
// description: >
//   Root-cause grouping for a hotel's guest rooms. From the room of each finding it walks to
//   what holds or serves the room: its floor and its building, the fresh-air unit that serves
//   its zone, and the chilled-water riser its fan coil hangs on (a Collection that has the fan
//   coil as a part). For each of them it counts the findings' rooms under it against the rooms
//   under it that the findings' rule judges: a floor where 12 of its 12 judged rooms show the
//   fault explains them better than twelve separate room faults do. barid.fdd.groups asks it
//   about the findings of one rule in one episode and puts the rooms a cause explains on one
//   card.
// params:
//   findings: List of finding ids, the findings of one rule in one episode.
//   scope: List of the zone ids the rule judges, or null for every guest-room zone.
//   limit: Maximum number of rows to return.
// returns:
//   id: The floor, building, fresh-air unit or riser.
//   kind: Its label (Floor, Building, MAU or Collection).
//   name: Its name, or null.
//   level: A floor's level, else null.
//   alarmed: How many of the findings' rooms it holds or serves.
//   judged: How many rooms it holds or serves that the rule judges, counted up to 1000.
//   zones: The zones of the findings' rooms it holds or serves, sorted.
// ---
MATCH (f:Finding)-[:ON]->(z:Zone)-[:HAS_ROOM]->(:GuestRoom)
WHERE f.id IN $findings
WITH DISTINCT z
WITH z, COLLECT { MATCH (z)<-[:HAS_ZONE]-(x:Floor) RETURN x LIMIT 1 }
      + COLLECT { MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(x:Building) RETURN x LIMIT 1 }
      + COLLECT { MATCH (z)<-[:SERVES]-(x:MAU) RETURN x LIMIT 10 }
      + COLLECT { MATCH (z)<-[:SERVES]-(:FCU)<-[:HAS_PART]-(x:Collection) RETURN DISTINCT x LIMIT 10 }
      AS things
UNWIND things AS u
WITH u, z ORDER BY z.id
WITH u, collect(z.id) AS zones
RETURN u.id AS id, coalesce(u.primary_label, head(labels(u))) AS kind, u.name AS name, u.level AS level, size(zones) AS alarmed,
       size(COLLECT {
         MATCH (u) (()-[:HAS_FLOOR|HAS_ZONE|SERVES|HAS_PART]->()){1,2} (s:Zone)
         WHERE ($scope IS NULL AND EXISTS { (s)-[:HAS_ROOM]->(:GuestRoom) }) OR s.id IN $scope
         RETURN DISTINCT s.id LIMIT 1000
       }) AS judged,
       zones
ORDER BY kind, id
LIMIT $limit
