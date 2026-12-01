// ---
// id: agent_saving_days
// title: Daily chilled-water use inside and outside a schedule fault's window
// description: >
//   Graph facts the savings estimator needs for a schedule fault (cooling on days the building
//   should have been closed, or outside Ramadan working hours): the building's chilled-water
//   day profiles of the given day types over the whole data, each flagged as inside or outside
//   the fault's window, with the building's weekend days and every operating schedule the
//   faulted unit follows (FOLLOWS_SCHEDULE, each edge in force from its `from` to its `until`
//   date, inclusive, a missing bound unbounded). The estimator judges each day by the schedule
//   in force on it, as the weekend rule does, and compares the days inside the window with the
//   same kind of day outside.
// audience: harness
// params:
//   fault: Fault id.
//   day_types: Campus day types to return (term, break, ramadan, saturday, closed).
// returns:
//   fault: Fault id.
//   rule: Rule id.
//   equipment: Id of the faulted equipment.
//   building: Building id.
//   meter: The building's chilled-water meter.
//   weekend_dows: ISO weekdays of the building's weekend.
//   schedules: The unit's FOLLOWS_SCHEDULE edges, each {from, until, schedule} with its inclusive
//     dates (null when unbounded) and the OperatingSchedule's properties; empty without one.
//   window: First and last local day of the fault.
//   days: Day profiles [{day, dow, day_type, season, kwh, inside}], at most 4000 (ten years).
//   simulated: True when the site's data is simulated.
// ---
MATCH (f:Fault {id: $fault})-[:ON]->(eq)
MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(s:Site)
WITH f, eq, b, s LIMIT 1
MATCH (b)<-[:METERS]-(m:Meter {kind: 'chilledwater'})
WITH f, eq, b, s, m, date(f.first_seen) AS first, date(f.last_seen) AS last
RETURN f.id AS fault,
       f.rule_id AS rule,
       eq.id AS equipment,
       b.id AS building,
       m.id AS meter,
       coalesce(b.weekend_dows, s.weekend_dows) AS weekend_dows,
       COLLECT {
         MATCH (eq)-[v:FOLLOWS_SCHEDULE]->(sched:OperatingSchedule)
         RETURN {from: v.from, until: v.until, schedule: properties(sched)} AS version
         ORDER BY sched.id, v.from LIMIT 50
       } AS schedules,
       [toString(first), toString(last)] AS window,
       COLLECT {
         MATCH (m)-[:HAS_DAY]->(d:DayProfile)
         WHERE d.day_type IN $day_types
         RETURN {day: toString(d.day), dow: d.dow, day_type: d.day_type, season: d.season, kwh: d.kwh,
                 inside: d.day >= first AND d.day <= last}
         ORDER BY d.day LIMIT 4000
       } AS days,
       coalesce(s.simulated, false) AS simulated
LIMIT 1
