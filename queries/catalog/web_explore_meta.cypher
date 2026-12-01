// ---
// id: web_explore_meta
// title: The day every screen stands on, the site's time zone and the store it reads
// description: >
//   The as-of day is the day of the agent's latest judgments: the screens show the campus on that
//   morning. The site's time zone turns it into an instant; the bundle names the store.
// returns:
//   as_of_day: Day of the latest judgments, YYYY-MM-DD.
//   tz: The site's IANA time zone.
//   store: Id of the store the bundle was exported from.
// ---
MATCH (j:Judgment)
WITH max(j.as_of) AS day
MATCH (s:Site), (b:Bundle)
RETURN toString(day) AS as_of_day, s.tz AS tz, b.id AS store
ORDER BY store
LIMIT 1
