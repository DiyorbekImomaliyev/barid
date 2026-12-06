// ---
// id: agent_faults
// title: Faults the rules recorded, most severe first, with their equipment and zones
// description: >
//   The fault list, filtered by building, rule and status and by a date window that the
//   fault must overlap (any filter may be null). Severity is the rule engine's score in [0, 1]
//   with its level (low, medium, high, critical): it is a fact computed by code and must be
//   quoted, never re-estimated. `hours` is the time the fault condition held; `days` the local
//   days it touched. Zones are the zones downstream of the equipment that show its symptoms.
// params:
//   building:
//     type: string?
//     description: Building id, or null for the whole site.
//   rule:
//     type: string?
//     description: Rule id, or null for every rule.
//   status:
//     type: string?
//     values: [open, resolved]
//     description: open, resolved, or null for both.
//   since:
//     type: date?
//     description: First local date of the window (YYYY-MM-DD), or null.
//   until:
//     type: date?
//     description: Last local date of the window (YYYY-MM-DD), or null.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of faults to return.
// returns:
//   fault: Fault id.
//   rule: Rule id.
//   code: Rule code.
//   title: Rule title.
//   diagnosis: Fault class the rule points to.
//   equipment: Id of the equipment or zone the fault is on.
//   equipment_label: Its primary label.
//   buildings: Buildings where the fault's symptom zones are, at most 100.
//   severity: Rule-derived severity score in [0, 1].
//   severity_level: low, medium, high or critical.
//   status: open or resolved.
//   first_seen: Start of the first episode (local time).
//   last_seen: End of the last episode (local time).
//   hours: Hours the condition held.
//   episodes: Number of episodes.
//   days: Number of local days touched.
//   zones: Symptom zones, at most 1000 (a site's zones).
// ---
MATCH (f:Fault)-[:ON]->(eq)
WHERE ($rule IS NULL OR EXISTS { MATCH (f)-[:DETECTED_BY]->(:Rule {id: $rule}) })
  AND ($status IS NULL OR f.status = $status)
  AND ($since IS NULL OR date(f.last_seen) >= date($since))
  AND ($until IS NULL OR date(f.first_seen) <= date($until))
WITH f, eq, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)
  RETURN DISTINCT b.id ORDER BY b.id LIMIT 100
} AS buildings
WHERE $building IS NULL OR $building IN buildings
RETURN f.id AS fault,
       f.rule_id AS rule,
       f.code AS code,
       f.title AS title,
       f.diagnosis AS diagnosis,
       eq.id AS equipment,
       eq.primary_label AS equipment_label,
       buildings,
       f.severity AS severity,
       f.severity_level AS severity_level,
       f.status AS status,
       toString(f.first_seen) AS first_seen,
       toString(f.last_seen) AS last_seen,
       round(f.active_minutes / 60.0, 1) AS hours,
       f.episodes AS episodes,
       f.days AS days,
       COLLECT { MATCH (f)-[:SYMPTOM_IN]->(z:Zone) RETURN z.id ORDER BY z.id LIMIT 1000 } AS zones
ORDER BY severity DESC, hours DESC, fault
LIMIT $limit
