// ---
// id: fdd_open_faults
// title: Open faults, most severe first, with what each one touches
// description: >
//   Every fault whose status is open (its latest episode reached the end of the data the rules
//   judged), most severe first, optionally for one building and above a severity floor. For
//   each fault it returns the rule that raised it and the diagnosis that rule names, the
//   equipment the fault is on, the buildings and zones that show its symptoms, the rooms in
//   those zones with their seats and how many distinct courses are timetabled there, and how
//   many ledger judgments already discuss it. Severity comes from the deterministic rules,
//   never from a model. Use it to choose what to look at first, then fdd_fault_context for
//   one fault in depth.
// params:
//   building: Building id, or null for every building.
//   min_severity: Lowest severity (0 to 1) to return, or null for every open fault.
//   limit: Maximum number of faults to return.
// returns:
//   fault: Fault id.
//   code: Short rule code, e.g. APAR-19 or CTX-WEEKEND.
//   title: What the rule checks.
//   diagnosis: Fault class the rule points to, e.g. cooling_capacity or schedule.
//   severity: Severity 0 to 1 (how far and how long beyond the threshold).
//   severity_level: low, medium or high.
//   equipment: Id of the equipment or zone the fault is on.
//   equipment_label: Its primary label, e.g. AHU, ETS or Zone.
//   buildings: Buildings whose zones show the symptoms, at most 100.
//   zones: Zones showing symptoms (the fault's own zone, or zones downstream of its equipment),
//     at most 1000 (a site's zones).
//   rooms: Rooms in those zones, at most 1000.
//   seats: Total capacity of those rooms.
//   courses: Distinct courses timetabled in those rooms, counted up to 1000.
//   first_seen: First sample of the first episode (site local time).
//   last_seen: Last sample of the latest episode.
//   active_hours: Hours the condition held, over all episodes.
//   judgments: Ledger judgments about this fault.
//   scenario: Scenario tag when the run was a labelled evaluation, else empty.
// ---
MATCH (f:Fault {status: 'open'})-[:ON]->(eq)
WHERE $min_severity IS NULL OR f.severity >= $min_severity
WITH f, eq, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)
  RETURN DISTINCT b.id ORDER BY b.id LIMIT 100
} AS buildings
WHERE $building IS NULL OR $building IN buildings
WITH f, eq, buildings, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(z:Zone)
  RETURN z.id ORDER BY z.id LIMIT 1000
} AS zones, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(:Zone)-[:HAS_ROOM]->(r:Room)
  RETURN DISTINCT r {.id, .capacity} LIMIT 1000
} AS rooms, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(:Zone)-[:HAS_ROOM]->(:Room)<-[:SCHEDULED_IN]-(c:Course)
  RETURN DISTINCT c.id LIMIT 1000
} AS courses
RETURN f.id AS fault,
       f.code AS code,
       f.title AS title,
       f.diagnosis AS diagnosis,
       f.severity AS severity,
       f.severity_level AS severity_level,
       eq.id AS equipment,
       eq.primary_label AS equipment_label,
       buildings,
       zones,
       [r IN rooms | r.id] AS rooms,
       reduce(total = 0, r IN rooms | total + coalesce(r.capacity, 0)) AS seats,
       size(courses) AS courses,
       f.first_seen AS first_seen,
       f.last_seen AS last_seen,
       round(f.active_minutes / 60.0, 1) AS active_hours,
       COUNT { MATCH (:Judgment)-[:ABOUT]->(f) } AS judgments,
       coalesce(f.scenario, '') AS scenario
ORDER BY severity DESC, last_seen DESC, fault
LIMIT $limit
