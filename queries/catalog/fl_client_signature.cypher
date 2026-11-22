// ---
// id: fl_client_signature
// title: A client's graph signature (store metadata only, never load)
// description: >
//   Run inside one client's own store. Summarises what the store knows about the client's
//   portfolio and climate: the share of buildings in each use group, the quartiles of log10
//   floor area, the weather station's cooling degree-days and the number of chilled-water
//   meters. No meter reading is touched, so the vector can leave the client without
//   revealing consumption. The federation clusters clients on it and matches newcomers to
//   the nearest cluster.
// params:
//   use_groups: Ordered use groups; the last one, 'Other', collects every use not listed before it.
// returns:
//   site: Site id.
//   buildings: Number of buildings.
//   use_mix: Share of buildings per use group, in the order of $use_groups.
//   log_area_p25: First quartile of log10(floor area in m2).
//   log_area_p50: Median of log10(floor area in m2).
//   log_area_p75: Third quartile of log10(floor area in m2).
//   cdd18: Cooling degree-days (base 18 degC) per year at the site's weather station.
//   meters: Number of chilled-water meters.
// ---
MATCH (b:Building)-[:LOCATED_AT]->(site:Site)-[:NEAREST_STATION]->(station:WeatherStation)
WITH site, station,
     count(b) AS buildings,
     collect(b.use_type) AS uses,
     percentileCont(log10(b.floor_area_m2), 0.25) AS log_area_p25,
     percentileCont(log10(b.floor_area_m2), 0.5) AS log_area_p50,
     percentileCont(log10(b.floor_area_m2), 0.75) AS log_area_p75
RETURN site.id AS site,
       buildings,
       [g IN $use_groups |
         toFloat(size([u IN uses WHERE u = g OR (g = 'Other' AND NOT u IN $use_groups)])) / buildings
       ] AS use_mix,
       log_area_p25, log_area_p50, log_area_p75,
       station.cdd18_per_year AS cdd18,
       COUNT { MATCH (m:Meter {kind: 'chilledwater'})-[:METERS]->(:Building) } AS meters
LIMIT 1
