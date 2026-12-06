// ---
// id: portfolio_energy_by_month
// title: Electricity by building and month across the sites, with the calendar of each month
// description: >
//   On a portfolio store: one row per building and month in a window. kwh is the building's own
//   electricity meter plus the plant electricity its chilled water took (cooling_kwh, from
//   cooling_kwh_th at its site's plant_kw_per_tr), so buildings on different plants compare on
//   one footing; kwh_per_m2 divides it by the building's floor area. calendar names the kinds of
//   whole-site event in that month (Ramadan, Eid, a public holiday, a term). Simulated data.
// params:
//   building:
//     type: string?
//     example: QA-DOH-HTL
//     description: Building id, or null for every building.
//   since:
//     type: date
//     example: '2025-01-01'
//     description: First month, as any day in it (YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-12-31'
//     description: Last month, as any day in it (YYYY-MM-DD).
//   limit:
//     type: int
//     range: [1, 5000]
//     description: Maximum number of rows to return.
// returns:
//   month: The month, YYYY-MM.
//   site: Site id.
//   building: Building id.
//   kwh: Electricity, kWh - building_kwh plus cooling_kwh.
//   building_kwh: The building's electricity meter, kWh.
//   cooling_kwh: Plant electricity for its chilled water, kWh.
//   cooling_kwh_th: Its chilled water, kWh_th.
//   kwh_per_m2: kwh per square metre of floor area, or null without an area.
//   hours: Hours with readings in the month.
//   calendar: Kinds of whole-site event in the month at its site, at most 20.
// ---
MATCH (b:Building)-[u:USED]->(m:Month)
WHERE ($building IS NULL OR b.id = $building)
  AND m.first_day >= date.truncate('month', date($since))
  AND m.first_day <= date($until)
MATCH (b)-[:LOCATED_AT]->(s:Site)
RETURN m.id AS month,
       s.id AS site,
       b.id AS building,
       u.kwh AS kwh,
       u.building_kwh AS building_kwh,
       u.cooling_kwh AS cooling_kwh,
       u.cooling_kwh_th AS cooling_kwh_th,
       round(u.kwh / b.floor_area_m2, 2) AS kwh_per_m2,
       u.hours AS hours,
       COLLECT {
         MATCH (e:Event)-[:DURING]->(m) WHERE EXISTS { (e)-[:AFFECTS]->(s) }
         RETURN DISTINCT e.kind AS kind ORDER BY kind LIMIT 20
       } AS calendar
ORDER BY month, site, building
LIMIT $limit
