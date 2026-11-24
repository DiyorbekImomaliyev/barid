// ---
// id: agent_saving_days
// title: Daily chilled-water use inside and outside a schedule fault's window
// description: >
//   Graph facts the savings estimator needs for a schedule fault (cooling on days the building
//   should have been closed, or outside Ramadan working hours): the building's chilled-water
//   day profiles of the given day types over the whole data, each flagged as inside or outside
//   the fault's window, with the building's weekend days and the day types the faulted unit's
//   operating schedule keeps no hours for (the days the weekend rule judges). The estimator
//   compares the days inside with the same kind of day outside.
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
//   schedule: Id of the operating schedule the faulted unit follows, or null.
//   off_day_types: Day types that schedule keeps no hours for, or null without a schedule.
//   window: First and last local day of the fault.
//   days: Day profiles [{day, dow, day_type, season, kwh, inside}].
//   simulated: True when the site's data is simulated.
// ---
MATCH (f:Fault {id: $fault})-[:ON]->(eq)
MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)-[:LOCATED_AT]->(s:Site)
WITH f, eq, b, s LIMIT 1
MATCH (b)<-[:METERS]-(m:Meter {kind: 'chilledwater'})
WITH f, eq, b, s, m, date(f.first_seen) AS first, date(f.last_seen) AS last, head(COLLECT {
  MATCH (eq)-[:FOLLOWS_SCHEDULE]->(sched:OperatingSchedule)
  RETURN sched ORDER BY sched.id LIMIT 1
}) AS sched
RETURN f.id AS fault,
       f.rule_id AS rule,
       eq.id AS equipment,
       b.id AS building,
       m.id AS meter,
       coalesce(b.weekend_dows, s.weekend_dows) AS weekend_dows,
       sched.id AS schedule,
       CASE WHEN sched IS NULL THEN null
            ELSE [k IN sched.precedence WHERE size(sched[k + '_start_min']) = 0] END AS off_day_types,
       [toString(first), toString(last)] AS window,
       COLLECT {
         MATCH (m)-[:HAS_DAY]->(d:DayProfile)
         WHERE d.day_type IN $day_types
         RETURN {day: toString(d.day), dow: d.dow, day_type: d.day_type, season: d.season, kwh: d.kwh,
                 inside: d.day >= first AND d.day <= last}
         ORDER BY d.day
       } AS days,
       coalesce(s.simulated, false) AS simulated
LIMIT 1
