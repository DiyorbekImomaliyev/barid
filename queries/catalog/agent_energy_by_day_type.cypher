// ---
// id: agent_energy_by_day_type
// title: A building's chilled-water use over a window, grouped by day type and day of week
// description: >
//   How much cooling a building used on each kind of day: per campus day type and ISO day
//   of week, the number of days, the mean, lowest and highest daily energy and the total.
//   Comparing the same window across two years, or weekdays with Fridays and Saturdays,
//   shows whether a building cooled when it should have been closed.
// params:
//   building: Building id.
//   since: First local date (YYYY-MM-DD).
//   until: Last local date (YYYY-MM-DD).
// returns:
//   day_type: Campus day type.
//   dow: ISO day of week.
//   days: Number of days.
//   mean_kwh: Mean daily chilled-water energy, kWh thermal.
//   min_kwh: Lowest daily energy.
//   max_kwh: Highest daily energy.
//   total_kwh: Sum over the days.
// ---
MATCH (:Building {id: $building})<-[:METERS]-(m:Meter {kind: 'chilledwater'})-[:HAS_DAY]->(d:DayProfile)
WHERE d.day >= date($since) AND d.day <= date($until)
RETURN d.day_type AS day_type,
       d.dow AS dow,
       count(*) AS days,
       round(avg(d.kwh), 1) AS mean_kwh,
       round(min(d.kwh), 1) AS min_kwh,
       round(max(d.kwh), 1) AS max_kwh,
       round(sum(d.kwh), 1) AS total_kwh
ORDER BY day_type, dow
LIMIT 50
