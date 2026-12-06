// ---
// id: agent_ets_capacity
// title: Energy transfer stations - contracted capacity against the peak load they carried
// description: >
//   Is a building short of cooling capacity? For each ETS (or one), its contracted capacity
//   and design chilled-water temperature difference, the building it serves, and the largest
//   hourly chilled-water load that building drew in the window, converted to tons of
//   refrigeration (1 TR = 12,000 Btu/h = 3.516853 kW, so kWh in one hour / 3.516853) and as a
//   share of the contract. It also lists the low delta-T faults on the station: a station
//   that delivers its load at a third of its design delta-T needs about three times the flow,
//   which looks like a capacity shortage without being one.
// params:
//   ets:
//     type: string?
//     description: ETS id, or null for every station.
//   since:
//     type: date
//     example: '2025-03-01'
//     description: First local date (YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-03-01'
//     description: Last local date (YYYY-MM-DD).
// returns:
//   ets: ETS id.
//   building: Building it serves.
//   contracted_tr: Contracted capacity, TR.
//   design_delta_t_c: Design chilled-water temperature difference, K.
//   peak_tr: Largest hourly load in the window, TR.
//   peak_day: Day of that peak.
//   peak_share: peak_tr / contracted_tr.
//   delta_t_faults: Low delta-T faults on the station [{fault, status, severity, first_seen, last_seen, hours}],
//     the first 1000.
// ---
MATCH (e:ETS)-[:SERVES_BUILDING]->(b:Building)
WHERE $ets IS NULL OR e.id = $ets
OPTIONAL MATCH (b)<-[:METERS]-(:Meter {kind: 'chilledwater'})-[:HAS_DAY]->(d:DayProfile)
WHERE d.day >= date($since) AND d.day <= date($until)
WITH e, b, d ORDER BY d.peak_kwh DESC
WITH e, b, head(collect(d)) AS peak
RETURN e.id AS ets,
       b.id AS building,
       e.contracted_tr AS contracted_tr,
       e.design_delta_t_c AS design_delta_t_c,
       round(peak.peak_kwh / 3.516853, 1) AS peak_tr,
       toString(peak.day) AS peak_day,
       round(peak.peak_kwh / 3.516853 / e.contracted_tr, 3) AS peak_share,
       COLLECT {
         MATCH (e)<-[:ON]-(f:Fault)-[:DETECTED_BY]->(:Rule {id: 'ets_low_delta_t'})
         RETURN {fault: f.id, status: f.status, severity: f.severity, first_seen: toString(f.first_seen),
                 last_seen: toString(f.last_seen), hours: round(f.active_minutes / 60.0, 1)}
         ORDER BY f.first_seen LIMIT 1000
       } AS delta_t_faults
ORDER BY ets
LIMIT 20
