// ---
// id: function_space_unbooked_cooling
// title: Bind the function-room rule (a unit cooling rooms that no booking needs)
// description: >
//   One row per AHU that serves, through its VAV boxes and zones, at least one room the
//   events calendar books (an Event BOOKS it), and that exposes a supply-fan status. The rule
//   judges the unit against the booked intervals of agent_expected_use for those rooms, and
//   only between the first and the last booked day of their calendar: between two stated
//   bookings the rooms are known to be free, before the first and after the last nothing is
//   known. The unit's chilled-water meter is named so a finding can carry an estimate.
// phrase: cooled with no booking
// safety_floor: false
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: fan (supply-fan status) and ccv_cmd (cooling valve, null when absent).
//   params: spaces (the booked rooms served), scope, tz, known_from, known_until and meter.
// ---
MATCH (a:AHU)
WHERE $equipment IS NULL OR a.id IN $equipment
WITH a, COLLECT {
  MATCH (a) (()-[:FEEDS|SERVES]->()){1,2} (:Zone)-[:HAS_ROOM]->(r:Room)
  WHERE EXISTS { (r)<-[:BOOKS]-(:Event) }
  RETURN DISTINCT r.id AS room ORDER BY room LIMIT 100
} AS spaces
WHERE size(spaces) > 0
MATCH (site:Site)<-[:LOCATED_AT]-(b:Building)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)-[:HAS_ROOM]->(:Room {id: head(spaces)})
WITH a, spaces, b, site,
  COLLECT {
    MATCH (r:Room)<-[:BOOKS]-(e:Event) WHERE r.id IN spaces
    RETURN e.first_day AS day ORDER BY day LIMIT 1
  } AS firsts,
  COLLECT {
    MATCH (r:Room)<-[:BOOKS]-(e:Event) WHERE r.id IN spaces
    RETURN e.last_day AS day ORDER BY day DESC LIMIT 1
  } AS lasts,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(a)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status']
      AND coalesce(p.part_class, 'Supply_Fan') IN ['Supply_Fan', 'Fan', 'Discharge_Fan']
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS fans,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(a)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class = 'Valve_Position_Command'
      AND p.part_class IN ['Chilled_Water_Coil', 'Cooling_Coil', 'Chilled_Water_Valve', 'Cooling_Valve']
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS valves,
  COLLECT {
    MATCH (m:Meter)-[:METERS]->(a)
    WHERE m.kind = 'chilledwater' AND m.stream_id IS NOT NULL
    RETURN m.stream_id ORDER BY m.id LIMIT 1
  } AS meters
WHERE size(fans) > 0
RETURN a.id AS equipment,
       {fan: head(fans), ccv_cmd: head(valves)} AS roles,
       {spaces: spaces, scope: b.id, tz: site.tz, known_from: toString(head(firsts)),
        known_until: toString(head(lasts)), meter: head(meters)} AS params
ORDER BY equipment
LIMIT 1000
