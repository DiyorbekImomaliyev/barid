// ---
// id: portfolio_sites
// title: The sites of a portfolio side by side
// description: >
//   On a portfolio store: one row per site with the store that holds its detail, its buildings
//   and floor area, its open findings and the cards that need a person (two counts, as one fault
//   can be many findings grouped onto one card), the electricity a year their priced cards add up to,
//   its electricity over each building's last 12 months held (building meter plus the plant
//   electricity its chilled water took) and per square metre, and the electricity its verified
//   fixes saved. The first portfolio answer: which site to look at first (at most 100 sites).
//   Simulated data; sums are taken in tenths of a kWh, so the order the graph is read in cannot
//   change a total.
// returns:
//   site: Site id.
//   name: Site name.
//   store: Registry id of the site store with the detail (stores/<store>.rl).
//   simulated: True when the site's data are simulated.
//   buildings: Its buildings.
//   floor_area_m2: Their floor area, square metres.
//   open_findings: Open findings over its buildings and rules, what the rules saw still running (a hotel floor's one fault is dozens of room findings).
//   open_cards: Cards that need a person, the number Today and Tonight show (open, not decided, not put aside by a note; one card per cause, so fewer than the findings), summed from FLAGGED_BY.cards_to_decide.
//   open_kwh_per_year: Electricity a year its open findings' priced cards add up to, kWh, or null when none is priced.
//   last_month: The last month its buildings have energy for, YYYY-MM.
//   kwh_last_12_months: Electricity over each building's last 12 months held, kWh.
//   kwh_per_m2_last_12_months: That per square metre of floor area.
//   verified_saved_kwh: Electricity its verified fixes saved over their reporting periods, kWh.
// ---
MATCH (s:Site)-[:DETAILED_IN]->(st:SiteStore)
MATCH (b:Building)-[:LOCATED_AT]->(s)
WITH s, st, b,
     COLLECT { MATCH (b)-[f:FLAGGED_BY]->(:Rule) RETURN f.open_findings AS n LIMIT 1000 } AS open_counts,
     COLLECT { MATCH (b)-[f:FLAGGED_BY]->(:Rule) RETURN f.cards_to_decide AS n LIMIT 1000 } AS to_decide,
     COLLECT {
       MATCH (b)-[f:FLAGGED_BY]->(:Rule) WHERE f.open_kwh_per_year IS NOT NULL
       RETURN toInteger(round(f.open_kwh_per_year * 10)) AS tenths LIMIT 1000
     } AS priced,
     COLLECT {
       MATCH (b)-[u:USED]->(m:Month)
       RETURN toInteger(round(u.kwh * 10)) AS tenths ORDER BY m.id DESC LIMIT 12
     } AS year
WITH s, st,
     count(b) AS buildings,
     sum(toInteger(round(coalesce(b.floor_area_m2, 0.0)))) AS floor_area_m2,
     sum(reduce(n = 0, x IN open_counts | n + x)) AS open_findings,
     sum(reduce(n = 0, x IN to_decide | n + x)) AS open_cards,
     sum(size(priced)) AS priced_edges,
     sum(reduce(n = 0, x IN priced | n + x)) AS priced_tenths,
     sum(reduce(n = 0, x IN year | n + x)) AS year_tenths
WITH s, st, buildings, floor_area_m2, open_findings, open_cards, priced_edges, priced_tenths, year_tenths,
     reduce(n = 0, x IN COLLECT {
       MATCH (s)<-[:LOCATED_AT]-(:Building)<-[:APPLIED_TO]-(:Intervention)-[:VERIFIED_BY]->(o:MeasuredOutcome)
       WHERE o.verdict = 'verified'
       RETURN toInteger(round(o.saved_kwh_elec * 10)) AS tenths LIMIT 1000
     } | n + x) AS saved_tenths
RETURN s.id AS site,
       s.name AS name,
       st.id AS store,
       s.simulated AS simulated,
       buildings,
       floor_area_m2,
       open_findings,
       open_cards,
       CASE WHEN priced_edges = 0 THEN null ELSE priced_tenths / 10.0 END AS open_kwh_per_year,
       head(COLLECT {
         MATCH (s)<-[:LOCATED_AT]-(:Building)-[:USED]->(m:Month) RETURN m.id AS month ORDER BY month DESC LIMIT 1
       }) AS last_month,
       year_tenths / 10.0 AS kwh_last_12_months,
       CASE WHEN floor_area_m2 = 0 THEN null ELSE round(year_tenths / 10.0 / floor_area_m2, 1) END
         AS kwh_per_m2_last_12_months,
       saved_tenths / 10.0 AS verified_saved_kwh
ORDER BY site
LIMIT 100
