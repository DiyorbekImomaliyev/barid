// ---
// id: agent_calendar
// title: Calendar events that overlap a window - Ramadan, Eid, holidays, closures and terms
// description: >
//   Events affecting the site that overlap the window, in order: Ramadan (with Qatar's
//   Ramadan working hours), Eid, public holidays, campus closures, academic terms and the
//   summer midday outdoor-work ban. Use it to tell an operating fault from a calendar day the
//   building was meant to run differently.
// params:
//   since:
//     type: date
//     example: '2025-03-01'
//     description: First local date (YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-03-01'
//     description: Last local date (YYYY-MM-DD).
// returns:
//   event: Event id.
//   kind: ramadan, eid, public_holiday, holiday, academic_term or outdoor_work_ban.
//   name: Event name.
//   first_day: First local day (inclusive).
//   last_day: Last local day (inclusive).
//   work_hours: Ramadan working hours as [start, end] minutes after midnight, when defined.
// ---
MATCH (e:Event)-[:AFFECTS]->(:Site)
WHERE e.first_day <= date($until) AND e.last_day >= date($since)
RETURN e.id AS event,
       e.kind AS kind,
       e.name AS name,
       toString(e.first_day) AS first_day,
       toString(e.last_day) AS last_day,
       CASE WHEN e.work_start_min IS NULL THEN null ELSE [e.work_start_min, e.work_end_min] END AS work_hours
ORDER BY first_day, event
LIMIT 100
