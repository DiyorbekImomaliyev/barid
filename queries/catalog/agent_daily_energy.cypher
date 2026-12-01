// ---
// id: agent_daily_energy
// title: A building's daily chilled-water use over a window, day by day
// description: >
//   One row per local day from the building's chilled-water meter day profiles: the day's
//   total cooling energy, its peak hour, the day of week (ISO: Monday 1 ... Sunday 7; the
//   Qatari weekend is Friday 5 and Saturday 6), the campus day type (term, break, ramadan,
//   saturday, closed) and the season. Day profiles are aggregates kept in the graph; the
//   hourly series behind them stay in Parquet.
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
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of days to return.
// returns:
//   day: Local date.
//   dow: ISO day of week.
//   day_type: Campus day type.
//   regime: Timetable regime of the day.
//   season: summer, shoulder or winter.
//   kwh: Chilled-water energy that day, kWh thermal.
//   peak_kwh: Largest hourly chilled-water energy that day, kWh thermal.
// ---
MATCH (:Building {id: $building})<-[:METERS]-(m:Meter {kind: 'chilledwater'})-[:HAS_DAY]->(d:DayProfile)
WHERE d.day >= date($since) AND d.day <= date($until)
RETURN toString(d.day) AS day,
       d.dow AS dow,
       d.day_type AS day_type,
       d.regime AS regime,
       d.season AS season,
       d.kwh AS kwh,
       d.peak_kwh AS peak_kwh
ORDER BY day
LIMIT $limit
