// ---
// id: agent_fault_detail
// title: One fault in full - its rule, its equipment, the supply path to it and the rooms it affects
// description: >
//   Everything the graph knows about one fault: the rule that found it (source, symptom and
//   likely causes), the full note, how far beyond its threshold it went, the chain of cooling
//   supply from the district plant down to the faulted equipment, each symptom zone with its
//   rooms and how many class meetings a week each room has in the timetable, and the operating
//   schedule that the faulted unit (or, for a zone, the units serving it) follows. The weekend
//   and Ramadan rules judge a unit against that schedule's hours for the day's type. A work
//   order can change a unit's schedule from a date: each version is in force from its `from` to
//   its `until` date, and only the versions in force at some time during the fault are shown.
// params:
//   fault:
//     type: string
//     pattern: ^[a-z0-9_]+:.+:[0-9]{8}T[0-9]{4}$
//     description: Fault id.
// returns:
//   fault: Fault id.
//   rule: The rule, with its source, symptom and likely causes.
//   equipment: The equipment or zone the fault is on.
//   severity: Rule-derived severity score in [0, 1].
//   severity_level: low, medium, high or critical.
//   status: open or resolved.
//   first_seen: Start of the first episode.
//   last_seen: End of the last episode.
//   hours: Hours the condition held.
//   magnitude: Mean excess beyond the threshold, in unit.
//   peak: Peak excess beyond the threshold, in unit.
//   unit: Unit of magnitude and peak.
//   note: Human-readable account of the fault.
//   supply_path: Ids from the cooling plant down to the equipment, along the longest chain; between
//     chains of one length (a guest room's fan-coil unit and its corridor's make-up air unit), the
//     first by the kinds of its units, then by their ids.
//   zones: Symptom zones, each with its rooms and their weekly scheduled meetings; at most 1000
//     zones (a site's zones) of at most 100 rooms.
//   schedules: Operating schedules in force during the fault, each {unit, schedule, from, until,
//     hours}, at most 50. from and until are the inclusive dates the unit follows it, null when unbounded.
//     hours lists every day type in the order that decides a date's type (closed, saturday,
//     ramadan, term, break) with its local opening hours as HH:MM-HH:MM; an empty list means
//     the unit should be off all day. Closed days are Fridays, Saturdays outside term, public
//     holidays and Eid closures.
// ---
MATCH (f:Fault {id: $fault})-[:ON]->(eq)
OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
OPTIONAL MATCH path = (eq) (()<-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES]-()){0,4} (:CoolingPlant)
WITH f, eq, r, path
ORDER BY length(path) DESC, [n IN nodes(path) | n.primary_label], [n IN nodes(path) | n.id]
LIMIT 1
RETURN f.id AS fault,
       r {.id, .code, .title, .source, .symptom, .causes} AS rule,
       {id: eq.id, label: eq.primary_label, name: eq.name} AS equipment,
       f.severity AS severity,
       f.severity_level AS severity_level,
       f.status AS status,
       toString(f.first_seen) AS first_seen,
       toString(f.last_seen) AS last_seen,
       round(f.active_minutes / 60.0, 1) AS hours,
       f.magnitude AS magnitude,
       f.peak AS peak,
       f.unit AS unit,
       f.note AS note,
       CASE WHEN path IS NULL THEN [eq.id] ELSE [n IN reverse(nodes(path)) | n.id] END AS supply_path,
       COLLECT {
         MATCH (f)-[:SYMPTOM_IN]->(z:Zone)
         RETURN {zone: z.id, rooms: COLLECT {
           MATCH (z)-[:HAS_ROOM]->(room:Room)
           RETURN {room: room.id, name: room.name, use: room.use,
                   weekly_meetings: COUNT { MATCH (room)<-[s:SCHEDULED_IN]-(:Course) WHERE s.regime = 'regular' }}
           ORDER BY room.id LIMIT 100
         }} ORDER BY z.id LIMIT 1000
       } AS zones,
       COLLECT {
         MATCH (eq) (()<-[:FEEDS|SERVES]-()){0,2} (u)
         MATCH (u)-[v:FOLLOWS_SCHEDULE]->(s:OperatingSchedule)
         WHERE (v.from IS NULL OR date(v.from) <= date(coalesce(f.last_seen, f.first_seen)))
           AND (v.until IS NULL OR date(v.until) >= date(f.first_seen))
         RETURN DISTINCT {unit: u.id, schedule: s.id, from: toString(v.from), until: toString(v.until),
                          hours: [k IN s.precedence | {day_type: k, hours: [
           i IN range(0, size(s[k + '_start_min']) - 1) |
           right('0' + toString(s[k + '_start_min'][i] / 60), 2) + ':'
           + right('0' + toString(s[k + '_start_min'][i] % 60), 2) + '-'
           + right('0' + toString(s[k + '_end_min'][i] / 60), 2) + ':'
           + right('0' + toString(s[k + '_end_min'][i] % 60), 2)
         ]}]} AS unit ORDER BY unit.unit, coalesce(unit.from, '') LIMIT 50
       } AS schedules
LIMIT 1
