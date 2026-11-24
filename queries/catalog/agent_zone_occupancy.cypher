// ---
// id: agent_zone_occupancy
// title: Zones of a building against the timetable - who could be in them, and how long they were overcooled
// description: >
//   For each zone of one building: the unit that serves it (an AHU through its VAV box, or a
//   fan-coil unit), its floor area and setpoints, how many of its rooms are teaching rooms,
//   how many teaching rooms have no class at all in the timetable, the scheduled class-hours
//   per regular teaching week, and the hours the zone rules recorded it as cooled below its
//   setpoint (overcooled while unscheduled, or too cold). A zone that is cooled for thousands
//   of hours while none of its rooms has a class is being cooled with nobody in it.
// params:
//   building: Building id.
//   limit: Maximum number of zones to return.
// returns:
//   zone: Zone id.
//   served_by: AHU or FCU that serves the zone.
//   area_m2: Zone floor area in m2.
//   setpoint_c: Occupied cooling setpoint in degC.
//   unoccupied_setpoint_c: Unoccupied setpoint in degC.
//   rooms: Room ids.
//   teaching_rooms: Rooms used for teaching (classroom, auditorium, laboratory).
//   unscheduled_teaching_rooms: Teaching rooms with no class in the timetable.
//   weekly_class_hours: Scheduled class-hours per regular teaching week, over all its rooms.
//   overcooled_hours: Hours recorded by zone_overcooled_unscheduled.
//   too_cold_hours: Hours recorded by zone_too_cold.
//   open_zone_faults: Open faults on the zone.
// ---
MATCH (:Building {id: $building})-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(z:Zone)
OPTIONAL MATCH (unit)-[:FEEDS|SERVES*1..2]->(z)
WHERE unit:AHU OR unit:FCU
WITH z, collect(DISTINCT unit.id) AS units, COLLECT {
  MATCH (z)-[:HAS_ROOM]->(r:Room)
  RETURN r ORDER BY r.id
} AS rooms
WITH z, units, rooms,
     [r IN rooms WHERE r.use IN ['classroom', 'auditorium', 'lecture_hall', 'laboratory', 'computer_lab']] AS teaching
RETURN z.id AS zone,
       units[0] AS served_by,
       z.area_m2 AS area_m2,
       z.setpoint_c AS setpoint_c,
       z.unoccupied_setpoint_c AS unoccupied_setpoint_c,
       [r IN rooms | r.id] AS rooms,
       size(teaching) AS teaching_rooms,
       size([r IN teaching WHERE NOT EXISTS { (r)<-[:SCHEDULED_IN]-(:Course) }]) AS unscheduled_teaching_rooms,
       round(reduce(total = 0.0, s IN COLLECT {
         MATCH (z)-[:HAS_ROOM]->(:Room)<-[s:SCHEDULED_IN]-(:Course)
         WHERE s.regime = 'regular'
         RETURN s
       } | total + (s.end_min - s.start_min) / 60.0), 1) AS weekly_class_hours,
       round(reduce(total = 0.0, f IN COLLECT {
         MATCH (f:Fault {rule_id: 'zone_overcooled_unscheduled'})-[:ON]->(z) RETURN f
       } | total + f.active_minutes / 60.0), 1) AS overcooled_hours,
       round(reduce(total = 0.0, f IN COLLECT {
         MATCH (f:Fault {rule_id: 'zone_too_cold'})-[:ON]->(z) RETURN f
       } | total + f.active_minutes / 60.0), 1) AS too_cold_hours,
       COLLECT { MATCH (f:Fault {status: 'open'})-[:ON]->(z) RETURN f.id ORDER BY f.id } AS open_zone_faults
ORDER BY overcooled_hours DESC, zone
LIMIT $limit
