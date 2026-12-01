// ---
// id: agent_hourly_profile
// title: When in the day a building cools - mean hourly chilled-water use by year
// description: >
//   The mean chilled-water energy in each local hour of the day (0 is 00:00-01:00) over the
//   days of one building in a window, optionally only days of one campus day type, split by
//   calendar year so two years can be compared hour by hour. Computed from the 24-value shape
//   and daily total of each DayProfile. Shows, for example, whether cooling started at 06:00
//   on Ramadan working days that only run from 09:00 to 14:00.
// params:
//   building:
//     type: string
//     description: Building id.
//   since:
//     type: date
//     example: '2025-03-01'
//     description: First local date (YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-03-01'
//     description: Last local date (YYYY-MM-DD).
//   day_type:
//     type: string?
//     values: [term, break, ramadan, saturday, closed]
//     description: Campus day type (term, break, ramadan, saturday, closed), or null for every day.
// returns:
//   year: Calendar year.
//   hour: Local hour of the day, 0 to 23.
//   days: Number of days averaged.
//   mean_kwh: Mean chilled-water energy in that hour, kWh thermal.
// ---
MATCH (:Building {id: $building})<-[:METERS]-(m:Meter {kind: 'chilledwater'})-[:HAS_DAY]->(d:DayProfile)
WHERE d.day >= date($since) AND d.day <= date($until) AND ($day_type IS NULL OR d.day_type = $day_type)
UNWIND range(0, 23) AS hour
WITH d.day.year AS year, hour, count(*) AS days, avg(d.kwh * toFloatList(d.shape)[hour]) AS mean_kwh
RETURN year, hour, days, round(mean_kwh, 1) AS mean_kwh
ORDER BY year, hour
LIMIT 72
