// ---
// id: agent_energy_by_day_type
// title: A building's chilled-water use over a window, grouped by day type and day of week
// description: >
//   How much cooling a building used on each kind of day: per campus day type and ISO day
//   of week, the number of days, the mean, lowest and highest daily energy and the total.
//   Comparing the same window across two years, or weekdays with Fridays and Saturdays,
//   shows whether a building cooled when it should have been closed.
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
// returns:
//   day_type: Campus day type.
//   dow: ISO day of week.
//   days: Number of days.
//   mean_kwh: Mean daily chilled-water energy, kWh thermal. Like the total, it is summed in whole
//     watt-hours and divided once, so it does not depend on the order the engine reads the days
//     in (a float sum does, and can flip a rounding tie).
//   min_kwh: Lowest daily energy.
//   max_kwh: Highest daily energy.
//   total_kwh: Sum over the days.
// ---
MATCH (:Building {id: $building})<-[:METERS]-(m:Meter {kind: 'chilledwater'})-[:HAS_DAY]->(d:DayProfile)
WHERE d.day >= date($since) AND d.day <= date($until)
WITH d.day_type AS day_type,
     d.dow AS dow,
     count(*) AS days,
     sum(toInteger(round(d.kwh * 1000))) AS wh,
     min(d.kwh) AS lowest,
     max(d.kwh) AS highest
RETURN day_type,
       dow,
       days,
       round(toFloat(wh) / (1000 * days), 1) AS mean_kwh,
       round(lowest, 1) AS min_kwh,
       round(highest, 1) AS max_kwh,
       round(wh / 1000.0, 1) AS total_kwh
ORDER BY day_type, dow
LIMIT 50
