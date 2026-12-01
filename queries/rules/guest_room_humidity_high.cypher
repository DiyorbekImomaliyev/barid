// ---
// id: guest_room_humidity_high
// title: Bind the guest-room humidity guard (relative humidity above its alarm)
// description: >
//   One row per guest-room zone with a zone humidity sensor. The guard needs no expected use:
//   a room above its humidity alarm is a hazard whoever holds the key. Its findings carry the
//   safety floor, so feedback may lower their rank but never hide them.
// phrase: too humid
// safety_floor: true
// params:
//   equipment: List of zone ids to bind, or null for every guest-room zone.
// returns:
//   equipment: Zone id.
//   roles: rh, the zone's relative-humidity sensor.
//   params: The room (id and number) and the site's time zone.
// ---
MATCH (z:Zone)-[:HAS_ROOM]->(r:GuestRoom)
WHERE $equipment IS NULL OR z.id IN $equipment
MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building)-[:LOCATED_AT]->(site:Site)
WITH z, r, site, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(z)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
    AND p.brick_class = 'Zone_Air_Humidity_Sensor'
  RETURN p.stream_id ORDER BY p.id LIMIT 1
} AS sensors
WHERE size(sensors) > 0
RETURN z.id AS equipment,
       {rh: head(sensors)} AS roles,
       {room: r.id, number: r.number, tz: site.tz} AS params
ORDER BY equipment
LIMIT 5000
