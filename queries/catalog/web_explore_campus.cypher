// ---
// id: web_explore_campus
// title: The campus the explorer draws - every building, floor, zone, room, unit, schedule, event and class
// description: >
//   One row per part of the campus, for the browser to group: the bundle and the site, then the
//   buildings with their floors, zones and rooms, the cooling chain from the district plant through
//   each building's energy transfer station to the air units and fan coils, the operating
//   schedules and which unit follows which, the calendar events and the timetabled classes in
//   each room. A zone names its terminal unit, the air unit that feeds it and, for a fan-coil
//   zone, the transfer station that supplies its coil. Properties are as stored, without the
//   primary label; a site's or building's spatial location is left out (lat and lon carry it).
// returns:
//   part: Which list the row belongs to (bundle, site, building, floor, zone, room, ahu, follows,
//     schedule, ets, plant, event or meeting).
//   props: The node's stored properties; for a meeting, the class and its timetable slot.
//   links: The ids the row points at (a floor's building, a zone's floor, terminal, air unit and
//     transfer station, a room's zone, a unit's schedule).
// ---
MATCH (n:Bundle) RETURN 'bundle' AS part, properties(n) AS props, {} AS links ORDER BY n.id LIMIT 1
UNION ALL
MATCH (n:Site)
RETURN 'site' AS part, {k IN keys(n) WHERE k <> 'location' | k: n[k]} AS props, {} AS links ORDER BY n.id LIMIT 1
UNION ALL
MATCH (n:Building)
RETURN 'building' AS part, {k IN keys(n) WHERE k <> 'location' | k: n[k]} AS props, {} AS links
ORDER BY n.id LIMIT 1000
UNION ALL
MATCH (b:Building)-[:HAS_FLOOR]->(n:Floor)
RETURN 'floor' AS part, properties(n) AS props, {building: b.id} AS links ORDER BY n.id LIMIT 1000
UNION ALL
MATCH (f:Floor)-[:HAS_ZONE]->(n:Zone)
OPTIONAL MATCH (t)-[:SERVES]->(n) WHERE t:VAV OR t:FCU
OPTIONAL MATCH (a:AHU)-[:FEEDS]->(t)
OPTIONAL MATCH (e:ETS)-[:CHW_SUPPLIES]->(t)
RETURN 'zone' AS part, properties(n) AS props,
       {floor: f.id, terminal: t.id, terminal_kind: CASE WHEN t:VAV THEN 'VAV' WHEN t:FCU THEN 'FCU' END,
        ahu: a.id, ets: e.id} AS links
ORDER BY n.id LIMIT 10000
UNION ALL
MATCH (z:Zone)-[:HAS_ROOM]->(n:Room)
RETURN 'room' AS part, properties(n) AS props, {zone: z.id} AS links ORDER BY n.id LIMIT 10000
UNION ALL
MATCH (n:AHU)
OPTIONAL MATCH (e:ETS)-[:CHW_SUPPLIES]->(n)
RETURN 'ahu' AS part, properties(n) AS props, {ets: e.id} AS links ORDER BY n.id LIMIT 1000
UNION ALL
MATCH (u)-[r:FOLLOWS_SCHEDULE]->(s:OperatingSchedule)
RETURN 'follows' AS part, {} AS props,
       {unit: u.id, schedule: s.id, from: r.from, until: r.until} AS links
ORDER BY u.id, s.id LIMIT 1000
UNION ALL
MATCH (b:Building)-[:HAS_OPERATING_SCHEDULE]->(n:OperatingSchedule)
RETURN 'schedule' AS part, properties(n) AS props, {building: b.id} AS links ORDER BY n.id LIMIT 1000
UNION ALL
MATCH (n:ETS)-[:SERVES_BUILDING]->(b:Building)
RETURN 'ets' AS part, properties(n) AS props, {building: b.id} AS links ORDER BY n.id LIMIT 1000
UNION ALL
MATCH (n:CoolingPlant) RETURN 'plant' AS part, properties(n) AS props, {} AS links ORDER BY n.id LIMIT 1
UNION ALL
MATCH (n:Event) RETURN 'event' AS part, properties(n) AS props, {} AS links ORDER BY n.id LIMIT 1000
UNION ALL
MATCH (c:Course)-[r:SCHEDULED_IN]->(room:Room)
RETURN 'meeting' AS part,
       {course: c.code, title: c.title, enrolment: c.enrolment, dow: r.dow, start: r.start_min,
        end: r.end_min, regime: r.regime} AS props,
       {room: room.id} AS links
ORDER BY room.id, r.regime, r.dow, r.start_min, c.code LIMIT 100000
