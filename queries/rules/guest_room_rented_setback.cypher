// ---
// id: guest_room_rented_setback
// title: Bind the rented guest-room setback rule (ASHRAE 90.1-2019 addendum bk)
// description: >
//   One row per guest-room zone whose zone has a cooling set point and whose room has a
//   key-card occupancy status. The rule judges the room only inside the rented intervals of
//   agent_expected_use, split by that occupancy point: an absence counts from the moment the
//   key card goes out, against the set point the guest kept while in. The dehumidify command
//   of the fan coil serving the zone is bound when it exists (exception 2 of the standard).
// phrase: fully cooled while guests are out
// safety_floor: false
// params:
//   equipment: List of zone ids to bind, or null for every guest-room zone.
// returns:
//   equipment: Zone id.
//   roles: setpoint, occ and dehum (null when the fan coil has no dehumidify command).
//   params: The room (id and number), spaces and scope for expected use, and the site's time zone.
// ---
MATCH (z:Zone)-[:HAS_ROOM]->(r:GuestRoom)
WHERE $equipment IS NULL OR z.id IN $equipment
MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(site:Site)
WITH z, r, b, site,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(z)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class = 'Zone_Air_Temperature_Setpoint'
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS setpoints,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(r)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class = 'Occupancy_Status'
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS occs,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(:FCU)-[:SERVES]->(z)
    WHERE p.stream_id IS NOT NULL AND p.brick_class = 'Dehumidify_Command'
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS dehums
WHERE size(setpoints) > 0 AND size(occs) > 0
RETURN z.id AS equipment,
       {setpoint: head(setpoints), occ: head(occs), dehum: head(dehums)} AS roles,
       {room: r.id, number: r.number, spaces: [r.id], scope: b.id, tz: site.tz} AS params
ORDER BY equipment
LIMIT 5000
