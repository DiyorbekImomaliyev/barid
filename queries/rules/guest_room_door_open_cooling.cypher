// ---
// id: guest_room_door_open_cooling
// title: Bind the balcony-door interlock rule (fan coil cooling with the door open)
// description: >
//   One row per guest-room zone whose room has a door contact (Open_Close_Status) and whose
//   fan coil has a chilled-water valve command. Rooms without a balcony have no contact and do
//   not bind.
// phrase: cooling with the balcony door open
// safety_floor: false
// params:
//   equipment: List of zone ids to bind, or null for every guest-room zone.
// returns:
//   equipment: Zone id.
//   roles: door (the room's contact) and valve (the fan coil's chilled-water valve).
//   params: The room (id and number) and the site's time zone.
// ---
MATCH (z:Zone)-[:HAS_ROOM]->(r:GuestRoom)
WHERE $equipment IS NULL OR z.id IN $equipment
MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building)-[:LOCATED_AT]->(site:Site)
WITH z, r, site,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(r)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class = 'Open_Close_Status'
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS doors,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(:FCU)-[:SERVES]->(z)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class = 'Valve_Position_Command'
      AND coalesce(p.part_class, 'Chilled_Water_Coil') IN ['Chilled_Water_Coil', 'Cooling_Coil']
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS valves
WHERE size(doors) > 0 AND size(valves) > 0
RETURN z.id AS equipment,
       {door: head(doors), valve: head(valves)} AS roles,
       {room: r.id, number: r.number, tz: site.tz} AS params
ORDER BY equipment
LIMIT 5000
