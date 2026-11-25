// ---
// id: check_schedule_versions
// title: A unit follows at most one operating schedule on any date
// description: >
//   FOLLOWS_SCHEDULE edges are versioned: each is in force from its `from` date to its
//   `until` date, both inclusive, and a missing bound is unbounded. The calendar rules judge a
//   date by the one edge in force on it, so an edge whose `from` is after its `until`, or two
//   edges of one unit in force on a common date, would make that judgment ambiguous. An
//   inverted edge is reported once, as inverted, not also as an overlap, since it is in force
//   on no date. Returns violations; zero rows means pass.
// returns:
//   unit: Id of the unit with the bad edge or edges.
//   schedules: Ids of the schedule or schedules involved.
//   problem: What is wrong.
// ---
MATCH (u)-[v:FOLLOWS_SCHEDULE]->(s:OperatingSchedule)
WHERE v.from IS NOT NULL AND v.until IS NOT NULL AND v.from > v.until
RETURN u.id AS unit, [s.id] AS schedules, 'from ' + toString(v.from) + ' is after until ' + toString(v.until) AS problem
LIMIT 100
UNION ALL
MATCH (u)-[a:FOLLOWS_SCHEDULE]->(s1:OperatingSchedule), (u)-[b:FOLLOWS_SCHEDULE]->(s2:OperatingSchedule)
WHERE elementId(a) < elementId(b)
  AND coalesce(a.from <= a.until, true) AND coalesce(b.from <= b.until, true)
  AND (a.until IS NULL OR b.from IS NULL OR b.from <= a.until)
  AND (b.until IS NULL OR a.from IS NULL OR a.from <= b.until)
RETURN u.id AS unit, [s1.id, s2.id] AS schedules, 'two schedules in force on a common date' AS problem
LIMIT 100
