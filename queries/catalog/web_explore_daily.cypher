// ---
// id: web_explore_daily
// title: Daily cooling energy of every building and the district plant, every day the store holds
// description: >
//   One row per day for each chilled-water meter of a building or of the district plant, from the
//   meter's day profiles: the day's energy, its peak hour, the kind of day (term, break, closed,
//   Saturday or Ramadan), the timetable regime and whether nothing was scheduled. Air-unit meters
//   are left out; a building's meter already counts them.
// returns:
//   meter: Id of the meter.
//   day: The local day, YYYY-MM-DD.
//   kwh: Energy that day, in the meter's unit (kWh of cooling).
//   peak: Largest hourly energy that day.
//   day_type: Kind of day.
//   regime: Timetable regime (regular or ramadan).
//   idle: True when no room was scheduled that day.
// ---
MATCH (m:Meter {kind: 'chilledwater'})-[:METERS]->(t)
WHERE t:Building OR t:CoolingPlant
MATCH (m)-[:HAS_DAY]->(d:DayProfile)
RETURN m.id AS meter, toString(d.day) AS day, d.kwh AS kwh, d.peak_kwh AS peak, d.day_type AS day_type,
       d.regime AS regime, d.idle AS idle
ORDER BY meter, day
LIMIT 100000
