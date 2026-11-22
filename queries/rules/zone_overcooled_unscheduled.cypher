// ---
// id: zone_overcooled_unscheduled
// title: Bind the unscheduled-overcooling rule (zone cooled while none of its rooms has a class)
// description: >
//   One row per zone that contains timetabled rooms, has an air-temperature sensor and a
//   setpoint. The weekly timetable of every room in the zone is gathered from SCHEDULED_IN
//   relationships, and the site time zone from the Zone-Floor-Building-Site hierarchy.
//   The serving unit's supply-fan status is optional: when bound, the zone is only judged
//   while air is being delivered. This rule needs the graph: telemetry alone cannot tell an
//   empty classroom from a full one.
// params:
//   equipment: List of zone ids to bind, or null for every zone.
// returns:
//   equipment: Zone id.
//   roles: Role to Point.stream_id; fan is null when no serving unit exposes one.
//   params: setpoint_c, the site time zone and the weekly slots {dow, start_min, end_min}.
// ---
MATCH (z:Zone)-[:HAS_ROOM]->(:Room)
WHERE ($equipment IS NULL OR z.id IN $equipment) AND z.setpoint_c IS NOT NULL
WITH DISTINCT z
OPTIONAL MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building)-[:LOCATED_AT]->(site:Site)
WITH z, head(collect(site.tz)) AS tz, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(z)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
    AND p.brick_class IN ['Zone_Air_Temperature_Sensor', 'Air_Temperature_Sensor']
  RETURN p.stream_id ORDER BY p.id
} AS temps, COLLECT {
  MATCH (unit) (()-[:FEEDS|SERVES]->()){1,2} (z)
  WHERE unit:AHU OR unit:FCU
  MATCH (p:Point)-[:POINT_OF]->(unit)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
    AND p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status']
    AND coalesce(p.part_class, '') IN ['', 'Supply_Fan']
  RETURN p.stream_id ORDER BY unit.id
} AS fans, COLLECT {
  MATCH (z)-[:HAS_ROOM]->(:Room)<-[s:SCHEDULED_IN]-(:Course)
  RETURN DISTINCT s {.dow, .start_min, .end_min}
} AS slots
WITH z, tz, slots, head(temps) AS zone_temp, head(fans) AS fan
WHERE zone_temp IS NOT NULL
RETURN z.id AS equipment,
       {zone_temp: zone_temp, fan: fan} AS roles,
       {setpoint_c: z.setpoint_c, tz: tz, slots: slots} AS params
ORDER BY equipment
LIMIT 5000
