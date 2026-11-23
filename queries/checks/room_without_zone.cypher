// ---
// id: check_room_without_zone
// title: Every room belongs to an HVAC zone
// description: >
//   Rooms are where the timetable lives and zones are where the HVAC acts; a room outside
//   every zone breaks the join between a scheduled class and the equipment that conditions
//   it. Stores that model no zone-to-room links at all (for example Brick models of
//   buildings with rooms but no HVAC zones) are not judged. Returns violations; zero rows
//   means pass.
// ---
MATCH (r:Room)
WHERE NOT EXISTS { MATCH (:Zone)-[:HAS_ROOM]->(r) }
  AND EXISTS { MATCH (:Zone)-[:HAS_ROOM]->(:Room) }
RETURN r.id AS room
LIMIT 100
