// ---
// id: zone_overcooled_unscheduled
// title: Bind the unscheduled-overcooling rule (zone cooled below setpoint while none of its rooms has a class)
// description: >
//   One row per zone that contains at least one teaching room (classroom, auditorium, lecture
//   hall or laboratory, by Brick or RealEstateCore class or by room use), has an air-temperature
//   sensor and a comfort setpoint. Offices and other rooms that are never timetabled are left
//   out: for them "no class scheduled" says nothing about occupancy. From the graph it gathers
//   every SCHEDULED_IN slot of the zone's rooms (with its Ramadan or regular regime and whether
//   its course runs in summer), the academic terms and Ramadan periods affecting the site, and
//   the site time zone, so that a timetable only counts while it actually runs. The serving
//   unit's supply-fan status is optional: when bound, the zone is only judged while air is
//   being delivered. This rule needs the graph: telemetry alone cannot tell an empty classroom
//   from a full one.
// phrase: cooled while empty
// safety_floor: false
// params:
//   equipment: List of zone ids to bind, or null for every zone.
// returns:
//   equipment: Zone id.
//   roles: Role to Point.stream_id; fan is null when no serving unit exposes one.
//   params: setpoint_c, tz, slots [{dow, start_min, end_min, regime, summer}], terms [{start, end, kind}] and ramadan [{start, end}].
// ---
MATCH (z:Zone)-[:HAS_ROOM]->(r:Room)
WHERE ($equipment IS NULL OR z.id IN $equipment) AND z.setpoint_c IS NOT NULL
  AND (r.brick_class IN ['Classroom', 'rec:Classroom', 'Auditorium', 'Lecture_Hall', 'Laboratory']
       OR r.use IN ['classroom', 'auditorium', 'lecture_hall', 'laboratory', 'computer_lab'])
WITH DISTINCT z
OPTIONAL MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building)-[:LOCATED_AT]->(site:Site)
WITH z, head(collect(site)) AS site
WITH z, site, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(z)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
    AND p.brick_class IN ['Zone_Air_Temperature_Sensor', 'Air_Temperature_Sensor']
  RETURN p.stream_id ORDER BY p.id
} AS temps, COLLECT {
  MATCH (z) (()<-[:FEEDS|SERVES]-()){1,2} (unit)
  WHERE unit:AHU OR unit:FCU
  MATCH (p:Point)-[:POINT_OF]->(unit)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
    AND p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status']
    AND coalesce(p.part_class, '') IN ['', 'Supply_Fan']
  RETURN p.stream_id ORDER BY unit.id
} AS fans, COLLECT {
  MATCH (z)-[:HAS_ROOM]->(:Room)<-[s:SCHEDULED_IN]-(c:Course)
  RETURN DISTINCT s {.dow, .start_min, .end_min, .regime, summer: c.summer}
} AS slots, COLLECT {
  MATCH (e:Event {kind: 'academic_term'})-[:AFFECTS]->(site)
  RETURN {start: e.start, end: e.end, kind: e.term_kind}
} AS terms, COLLECT {
  MATCH (e:Event {kind: 'ramadan'})-[:AFFECTS]->(site)
  RETURN {start: e.start, end: e.end}
} AS ramadan
WITH z, site, slots, terms, ramadan, head(temps) AS zone_temp, head(fans) AS fan
WHERE zone_temp IS NOT NULL
RETURN z.id AS equipment,
       {zone_temp: zone_temp, fan: fan} AS roles,
       {setpoint_c: z.setpoint_c, tz: site.tz, slots: slots, terms: terms, ramadan: ramadan} AS params
ORDER BY equipment
LIMIT 5000
