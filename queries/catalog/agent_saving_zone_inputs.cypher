// ---
// id: agent_saving_zone_inputs
// title: Inputs to the zone standby saving estimate for one zone fault
// description: >
//   Graph facts the savings estimator needs for putting an overcooled, unscheduled zone into
//   standby: the zone's area and setpoints, the floor area of its teaching rooms that have no
//   class in the timetable, the building's net floor area, and the building's chilled-water
//   use over the 365 days that end on the fault's last day (fewer at the start of the data).
// audience: harness
// params:
//   fault: Fault id (a zone fault).
// returns:
//   fault: Fault id.
//   rule: Rule id.
//   hours: Hours the fault was active.
//   zone: Zone id.
//   zone_area_m2: Zone floor area in m2.
//   unscheduled_area_m2: Floor area of the zone's teaching rooms with no class in the timetable
//     (at most 100 rooms, added in room order).
//   setpoint_c: Occupied setpoint in degC.
//   unoccupied_setpoint_c: Unoccupied setpoint in degC.
//   building: Building id.
//   building_area_m2: Net floor area of the building in m2.
//   meter: The building's chilled-water meter.
//   window_end: Last local day of the 365-day window.
//   days: Days of data in the window.
//   building_kwh: Chilled-water energy of the building over the window, kWh thermal, summed in
//     whole watt-hours so it does not depend on the order the days are read in.
//   simulated: True when the site's data is simulated.
// ---
MATCH (f:Fault {id: $fault})-[:ON]->(z:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(s:Site)
MATCH (b)<-[:METERS]-(m:Meter {kind: 'chilledwater'})
WITH f, z, b, s, m, date(f.last_seen) AS window_end
OPTIONAL MATCH (m)-[:HAS_DAY]->(d:DayProfile)
WHERE d.day <= window_end AND d.day > window_end - duration({days: 365})
WITH f, z, b, s, m, window_end, count(d) AS days, sum(toInteger(round(d.kwh * 1000))) / 1000.0 AS building_kwh
RETURN f.id AS fault,
       f.rule_id AS rule,
       f.active_minutes / 60.0 AS hours,
       z.id AS zone,
       z.area_m2 AS zone_area_m2,
       reduce(total = 0.0, area IN COLLECT {
         MATCH (z)-[:HAS_ROOM]->(r:Room)
         WHERE r.use IN ['classroom', 'auditorium', 'lecture_hall', 'laboratory', 'computer_lab']
           AND NOT EXISTS { (r)<-[:SCHEDULED_IN]-(:Course) }
         RETURN r.area_m2 ORDER BY r.id LIMIT 100
       } | total + area) AS unscheduled_area_m2,
       z.setpoint_c AS setpoint_c,
       z.unoccupied_setpoint_c AS unoccupied_setpoint_c,
       b.id AS building,
       b.net_area_m2 AS building_area_m2,
       m.id AS meter,
       toString(window_end) AS window_end,
       days,
       building_kwh,
       coalesce(s.simulated, false) AS simulated
LIMIT 1
