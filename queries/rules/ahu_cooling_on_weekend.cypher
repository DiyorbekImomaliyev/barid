// ---
// id: ahu_cooling_on_weekend
// title: Bind the weekend rule (cooling on a weekend or public holiday with nothing scheduled)
// description: >
//   One row per AHU that has a supply-fan status and serves at least one zone of a building
//   located at a site. From the graph it gathers every FOLLOWS_SCHEDULE edge of the AHU (each
//   in force from its `from` to its `until` date, inclusive, a missing bound unbounded) and the
//   calendar its day types resolve from: public-holiday and closure events, academic terms and
//   Ramadan periods affecting the site. The rule judges each date by the schedule in force on
//   it, flagging the days that schedule keeps no hours for; a date with no schedule in force is
//   judged by the weekend days (building first, then site, else the Qatar default) and the
//   closures instead. The
//   timetable of every room the AHU serves is gathered too, so a class scheduled on a closed
//   day legitimately keeps the cooling on. A hotel is open every day and is not judged; its
//   function rooms are judged by their bookings instead (function_space_unbooked_cooling).
// phrase: cooling on a closed day
// safety_floor: false
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id; ccv_cmd is null when the AHU has no cooling-valve command.
//   params: tz, schedules [{from, until, schedule}] (each FOLLOWS_SCHEDULE edge's inclusive dates,
//     null when unbounded, and the OperatingSchedule's properties), weekend_dows, closures
//     [{start, end, name}], slots [{dow, start_min, end_min, regime, summer}], terms [{start, end, kind}]
//     and ramadan [{start, end}].
// ---
MATCH (ahu:AHU)-[:FEEDS]->(:VAV)-[:SERVES]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(site:Site)
WHERE $equipment IS NULL OR ahu.id IN $equipment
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
  MATCH (e:Event)-[:AFFECTS]->(site)
  WHERE e.kind IN ['public_holiday', 'holiday', 'eid']
  RETURN {start: e.start, end: e.end, name: e.name} ORDER BY e.kind DESC, e.start
} AS closures, COLLECT {
  MATCH (e:Event {kind: 'academic_term'})-[:AFFECTS]->(site)
  RETURN {start: e.start, end: e.end, kind: e.term_kind}
} AS terms, COLLECT {
  MATCH (e:Event {kind: 'ramadan'})-[:AFFECTS]->(site)
  RETURN {start: e.start, end: e.end}
} AS ramadan, COLLECT {
  MATCH (ahu)-[v:FOLLOWS_SCHEDULE]->(s:OperatingSchedule)
  RETURN {from: v.from, until: v.until, schedule: properties(s)} AS version ORDER BY s.id, v.from LIMIT 50
} AS schedules
WITH ahu, b, site, slots, closures, terms, ramadan, schedules,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  coalesce(head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]),
    head([p IN points WHERE p.brick_class = 'Cooling_Command' AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id])) AS ccv_cmd
WHERE fan IS NOT NULL
RETURN ahu.id AS equipment,
       {fan: fan, ccv_cmd: ccv_cmd} AS roles,
       {tz: site.tz, schedules: schedules, weekend_dows: coalesce(b.weekend_dows, site.weekend_dows),
        closures: closures, slots: slots, terms: terms, ramadan: ramadan} AS params
ORDER BY equipment
LIMIT 1000
