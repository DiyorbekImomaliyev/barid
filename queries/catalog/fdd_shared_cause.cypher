// ---
// id: fdd_shared_cause
// title: What the zones of some findings share, and how much of it shows the fault
// description: >
//   Root-cause grouping. From the zone of each finding it walks to what holds or serves the
//   zone: its floor and its building, the fresh-air unit that serves it, the chilled-water
//   riser its fan coil hangs on (a Collection that has the fan coil as a part) and the air unit
//   that feeds its terminal box. For each of them it counts the findings' zones under it against
//   the zones under it that the findings' rules judge: a floor where 12 of its 12 judged rooms
//   show the fault explains them better than twelve separate room faults do. barid.fdd.groups
//   asks it about the findings of one rule in one episode of a hotel's guest rooms, or of one
//   diagnosis in one episode of a campus, and puts the zones a cause explains on one card.
// params:
//   findings:
//     type: strings
//     description: List of finding ids on zones, the findings of one rule or diagnosis in one episode.
//   scope:
//     type: strings?
//     description: List of the zone ids the rules judge, or null for every guest-room zone.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rows to return.
// returns:
//   id: The floor, building, fresh-air unit, riser or air unit.
//   kind: Its label (Floor, Building, MAU, Collection or AHU).
//   name: Its name, or null.
//   level: A floor's level, else null.
//   alarmed: How many of the findings' zones it holds or serves.
//   judged: How many zones it holds or serves that the rules judge, counted up to 1000.
//   zones: The findings' zones it holds or serves, sorted.
// ---
MATCH (f:Finding)-[:ON]->(z:Zone)
WHERE f.id IN $findings
WITH DISTINCT z
WITH z, COLLECT { MATCH (z)<-[:HAS_ZONE]-(x:Floor) RETURN x LIMIT 1 }
      + COLLECT { MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(x:Building) RETURN x LIMIT 1 }
      + COLLECT { MATCH (z)<-[:SERVES]-(x:MAU) RETURN x LIMIT 10 }
      + COLLECT { MATCH (z)<-[:SERVES]-(:FCU)<-[:HAS_PART]-(x:Collection) RETURN DISTINCT x LIMIT 10 }
      + COLLECT { MATCH (z)<-[:SERVES]-(:VAV)<-[:FEEDS]-(x:AHU) RETURN DISTINCT x LIMIT 10 }
      AS things
UNWIND things AS u
WITH u, z ORDER BY z.id
WITH u, collect(z.id) AS zones
RETURN u.id AS id, coalesce(u.primary_label, head(labels(u))) AS kind, u.name AS name, u.level AS level, size(zones) AS alarmed,
       size(COLLECT {
         MATCH (u) (()-[:HAS_FLOOR|HAS_ZONE|SERVES|HAS_PART|FEEDS]->()){1,2} (s:Zone)
         WHERE ($scope IS NULL AND EXISTS { (s)-[:HAS_ROOM]->(:GuestRoom) }) OR s.id IN $scope
         RETURN DISTINCT s.id LIMIT 1000
       }) AS judged,
       zones
ORDER BY kind, id
LIMIT $limit
