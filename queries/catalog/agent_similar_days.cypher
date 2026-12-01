// ---
// id: agent_similar_days
// title: Days like this one - nearest day profiles by load shape, in the same building
// description: >
//   Vector search over the 24-hour load shape of the building's day profiles (cosine
//   similarity, rescaled to [0, 1]). Starting from one DayProfile it returns the days of the
//   same building whose hourly shape is most alike, with their day type and energy. A Friday
//   whose closest matches are teaching days was run like a teaching day.
// params:
//   day:
//     type: string
//     pattern: ^.+:[0-9]{4}-[0-9]{2}-[0-9]{2}$
//     description: DayProfile id, '<meter>:<YYYY-MM-DD>', e.g. 'ENG-M-CHW:2024-09-06'.
//   k:
//     type: int
//     range: [1, 50]
//     description: Number of similar days to return (the day itself comes first).
// returns:
//   day: DayProfile id.
//   date: Local date.
//   dow: ISO day of week.
//   day_type: Campus day type.
//   kwh: Chilled-water energy that day, kWh thermal.
//   score: Cosine similarity in [0, 1].
// ---
MATCH (q:DayProfile {id: $day})
MATCH (d:DayProfile)
SEARCH d IN (VECTOR INDEX day_profile_shape FOR q.shape WHERE d.building = q.building LIMIT $k) SCORE AS score
RETURN d.id AS day,
       toString(d.day) AS date,
       d.dow AS dow,
       d.day_type AS day_type,
       d.kwh AS kwh,
       round(score, 4) AS score
ORDER BY score DESC, day
LIMIT $k
