// ---
// id: ahu_cooling_on_weekend
// title: Bind the weekend rule (cooling on a weekend or public holiday with nothing scheduled)
// description: >
//   One row per AHU that has a supply-fan status and serves at least one zone of a building
//   located at a site. From the graph it gathers the site time zone, the weekend days
//   (building first, then site, else the Qatar default), public-holiday events affecting the
//   site, and the weekly timetable of every room the AHU serves, so a class scheduled on a
//   weekend legitimately keeps the cooling on.
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id; ccv_cmd is null when the AHU has no cooling-valve command.
//   params: tz, weekend_dows, closures [{start, end}] and slots [{dow, start_min, end_min}].
// ---
MATCH (ahu:AHU)-[:FEEDS]->(:VAV)-[:SERVES]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(site:Site)
WHERE $equipment IS NULL OR ahu.id IN $equipment
WITH ahu, head(collect(DISTINCT b)) AS b, head(collect(DISTINCT site)) AS site
WITH ahu, b, site, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ahu)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class, part: coalesce(p.part_class, '')}
} AS points, COLLECT {
  MATCH (ahu)-[:FEEDS]->(:VAV)-[:SERVES]->(:Zone)-[:HAS_ROOM]->(:Room)<-[s:SCHEDULED_IN]-(:Course)
  RETURN DISTINCT s {.dow, .start_min, .end_min}
} AS slots, COLLECT {
  MATCH (e:Event)-[:AFFECTS]->(site)
  WHERE e.kind IN ['public_holiday', 'holiday', 'eid']
  RETURN {start: e.start, end: e.end}
} AS closures
WITH ahu, b, site, slots, closures,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]) AS ccv_cmd
WHERE fan IS NOT NULL
RETURN ahu.id AS equipment,
       {fan: fan, ccv_cmd: ccv_cmd} AS roles,
       {tz: site.tz, weekend_dows: coalesce(b.weekend_dows, site.weekend_dows), closures: closures, slots: slots} AS params
ORDER BY equipment
LIMIT 1000
