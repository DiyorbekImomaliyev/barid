// ---
// id: ahu_cooling_ramadan_offhours
// title: Bind the Ramadan rule (cooling outside Ramadan working hours with nothing scheduled)
// description: >
//   One row per AHU that has a supply-fan status and serves a building at a site affected
//   by at least one Ramadan event. It gathers every FOLLOWS_SCHEDULE edge of the AHU (each in
//   force from its `from` to its `until` date, inclusive, a missing bound unbounded) and the
//   calendar its day types resolve from (closures, academic terms, Ramadan): the rule judges
//   each date that resolves to the ramadan day type against the Ramadan hours of the schedule
//   in force on it. A date with no schedule in force falls back to the Ramadan event's working
//   hours (work_start_min, work_end_min, else the configured Qatar window) on every non-weekend
//   Ramadan day. The weekly timetable of every room the AHU serves (with its
//   Ramadan or regular regime and the academic terms it runs in) exempts classes that run
//   outside those hours. A hotel keeps its hours through Ramadan and is not judged.
// phrase: cooling outside Ramadan hours
// safety_floor: false
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id; ccv_cmd is null when the AHU has no cooling-valve command.
//   params: tz, schedules [{from, until, schedule}] (each FOLLOWS_SCHEDULE edge's inclusive dates,
//     null when unbounded, and the OperatingSchedule's properties), weekend_dows, closures
//     [{start, end, name}], ramadan [{start, end, work_start_min, work_end_min}], slots
//     [{dow, start_min, end_min, regime, summer}] and terms [{start, end, kind}].
// ---
MATCH (ahu:AHU)-[:FEEDS]->(:VAV)-[:SERVES]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(site:Site)
WHERE ($equipment IS NULL OR ahu.id IN $equipment)
  AND EXISTS { MATCH (:Event {kind: 'ramadan'})-[:AFFECTS]->(site) }
WITH ahu, head(collect(DISTINCT b)) AS building, head(collect(DISTINCT site)) AS site
WHERE coalesce(building.use_type, '') <> 'hotel'
WITH ahu, building AS b, site, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ahu)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class, part: CASE
    WHEN p.part_class = 'Fan' AND EXISTS {
      MATCH (f:Equipment {id: p.part}) (()-[:SUPPLIES|SERVES]->()){1,3} (t)
      WHERE t:VAV OR t:FCU OR t:Zone OR t:Room
    } THEN 'Supply_Fan'
    WHEN p.part_class = 'Discharge_Fan' THEN 'Supply_Fan'
    WHEN p.part_class IN ['Chilled_Water_Valve', 'Cooling_Valve'] THEN 'Cooling_Coil'
    WHEN p.part_class IN ['Hot_Water_Valve', 'Heating_Valve'] THEN 'Heating_Coil'
    ELSE coalesce(p.part_class, '') END}
} AS points, COLLECT {
  MATCH (ahu)-[:FEEDS]->(:VAV)-[:SERVES]->(:Zone)-[:HAS_ROOM]->(:Room)<-[s:SCHEDULED_IN]-(c:Course)
  RETURN DISTINCT s {.dow, .start_min, .end_min, .regime, summer: c.summer}
} AS slots, COLLECT {
  MATCH (e:Event {kind: 'ramadan'})-[:AFFECTS]->(site)
  RETURN e {.start, .end, .work_start_min, .work_end_min}
} AS ramadan, COLLECT {
  MATCH (e:Event {kind: 'academic_term'})-[:AFFECTS]->(site)
  RETURN {start: e.start, end: e.end, kind: e.term_kind}
} AS terms, COLLECT {
  MATCH (e:Event)-[:AFFECTS]->(site)
  WHERE e.kind IN ['public_holiday', 'holiday', 'eid']
  RETURN {start: e.start, end: e.end, name: e.name} ORDER BY e.kind DESC, e.start
} AS closures, COLLECT {
  MATCH (ahu)-[v:FOLLOWS_SCHEDULE]->(s:OperatingSchedule)
  RETURN {from: v.from, until: v.until, schedule: properties(s)} AS version ORDER BY s.id, v.from LIMIT 50
} AS schedules
WITH ahu, b, site, slots, ramadan, terms, closures, schedules,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  coalesce(head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]),
    head([p IN points WHERE p.brick_class = 'Cooling_Command' AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id])) AS ccv_cmd
WHERE fan IS NOT NULL
RETURN ahu.id AS equipment,
       {fan: fan, ccv_cmd: ccv_cmd} AS roles,
       {tz: site.tz, schedules: schedules, weekend_dows: coalesce(b.weekend_dows, site.weekend_dows),
        closures: closures, ramadan: ramadan, slots: slots, terms: terms} AS params
ORDER BY equipment
LIMIT 1000
