// ---
// id: fdd_fault_context
// title: Everything the graph knows around one fault
// description: >
//   One row for one fault: the fault itself and its human-readable note; the rule that raised
//   it, with its provenance, symptom, likely causes and the thresholds it ran with; the
//   equipment it is on and that equipment's points (stream ids, Brick classes, units, quality);
//   the units upstream of it (at most four hops along the air and chilled-water distribution);
//   the zones and rooms showing its symptoms, with seats and timetabled courses; the calendar
//   events affecting the site that overlap the fault (Ramadan, public holidays, closures,
//   academic terms); what the ledger already says (judgments about it, interventions applied
//   to the same equipment or zones); and the other faults on the same equipment. This is the
//   evidence an explanation should cite; it carries no raw time series.
// params:
//   fault: Fault id.
// returns:
//   fault: Fault id.
//   code: Rule code.
//   title: What the rule checks.
//   status: open or resolved.
//   severity: Severity 0 to 1.
//   severity_level: low, medium or high.
//   first_seen: First sample of the first episode (site local time).
//   last_seen: Last sample of the latest episode.
//   active_hours: Hours the condition held, over all episodes.
//   episodes: Number of episodes in the case.
//   note: The fault's account in words (also what full-text search indexes).
//   rule: The rule {id, source, diagnosis, symptom, causes, thresholds}.
//   equipment: Id of the equipment or zone the fault is on.
//   equipment_label: Its label.
//   points: Its points [{stream_id, brick_class, unit, quality}].
//   upstream: Ids of units upstream of it.
//   zones: Symptomatic zones [{id, setpoint_c}].
//   rooms: Rooms in those zones [{id, use, capacity, courses}].
//   events: Overlapping site events [{id, kind, name, start, end}].
//   judgments: Ledger judgments about the fault [{id, model, claim, status}].
//   interventions: Interventions on the same equipment or zones [{id, action, status}].
//   other_faults: Other faults on the same equipment [{id, rule_id, status, severity}].
// ---
MATCH (f:Fault {id: $fault})-[:ON]->(eq)
OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
WITH f, eq, r, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building)-[:LOCATED_AT]->(s:Site)
  RETURN DISTINCT s
} AS sites
RETURN f.id AS fault,
       f.code AS code,
       f.title AS title,
       f.status AS status,
       f.severity AS severity,
       f.severity_level AS severity_level,
       f.first_seen AS first_seen,
       f.last_seen AS last_seen,
       round(f.active_minutes / 60.0, 1) AS active_hours,
       f.episodes AS episodes,
       f.note AS note,
       r {.id, .source, .diagnosis, .symptom, .causes, .thresholds} AS rule,
       eq.id AS equipment,
       labels(eq)[0] AS equipment_label,
       COLLECT {
         MATCH (p:Point)-[:POINT_OF]->(eq)
         RETURN p {.stream_id, .brick_class, .unit, quality: coalesce(p.quality, 'ok')} ORDER BY p.stream_id
       } AS points,
       COLLECT {
         MATCH (up) (()-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES]->()){1,4} (eq)
         RETURN DISTINCT up.id
       } AS upstream,
       COLLECT {
         MATCH (f)-[:SYMPTOM_IN]->(z:Zone)
         RETURN z {.id, .setpoint_c} ORDER BY z.id
       } AS zones,
       COLLECT {
         MATCH (f)-[:SYMPTOM_IN]->(:Zone)-[:HAS_ROOM]->(room:Room)
         RETURN DISTINCT room {.id, .use, .capacity,
                               courses: COUNT { MATCH (room)<-[:SCHEDULED_IN]-(c:Course) RETURN DISTINCT c }}
       } AS rooms,
       COLLECT {
         MATCH (e:Event)-[:AFFECTS]->(s:Site)
         WHERE s IN sites AND date(e.start) <= date(f.last_seen) AND date(e.end) >= date(f.first_seen)
         RETURN DISTINCT e {.id, .kind, .name, .start, .end} ORDER BY e.start
       } AS events,
       COLLECT {
         MATCH (j:Judgment)-[:ABOUT]->(f)
         RETURN j {.id, .model, .claim, .status}
       } AS judgments,
       COLLECT {
         MATCH (i:Intervention)-[:APPLIED_TO]->(target)
         WHERE target = eq OR EXISTS { MATCH (f)-[:SYMPTOM_IN]->(target) }
         RETURN DISTINCT i {.id, .action, .status}
       } AS interventions,
       COLLECT {
         MATCH (other:Fault)-[:ON]->(eq)
         WHERE other <> f
         RETURN other {.id, .rule_id, .status, .severity} ORDER BY other.last_seen DESC LIMIT 20
       } AS other_faults
LIMIT 1
