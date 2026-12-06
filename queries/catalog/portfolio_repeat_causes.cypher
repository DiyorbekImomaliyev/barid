// ---
// id: portfolio_repeat_causes
// title: Where the same cause repeats across sites, and where a fix for it was measured
// description: >
//   On a portfolio store: each cause the rules diagnose (a schedule left running, a low
//   chilled-water delta-T, overcooling, ...), with the sites and buildings where its findings
//   occur, how many of them are open, and every measured intervention that was applied against
//   it anywhere. A cause found at several sites is a process to fix once for the portfolio; a
//   cause with a verified fix at one site is a fix to copy to the others. Rules and causes keep
//   their site-store ids, so each place leads back into that site's store.
// params:
//   min_sites:
//     type: int
//     range: [1, 100]
//     description: Only causes found at this many sites or more (1 for every cause).
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of causes to return.
// returns:
//   cause: The diagnosis, as the site stores write it.
//   site_count: Sites where its findings occur.
//   sites: Those sites, at most 100.
//   places: Per building where it occurs, by site and building - the site, the building, its rules, and its findings and open findings; at most 1000.
//   rules: Rules that diagnose it, at most 100.
//   open_findings: Its open findings, summed over buildings.
//   findings: All its findings, summed over buildings.
//   measured_fixes: Interventions applied against it with a measured outcome - intervention, site, building, verdict and the electricity it saved (kWh); at most 100.
// ---
MATCH (c:Cause)<-[:DIAGNOSES]-(:Rule)<-[f:FLAGGED_BY]-(b:Building)-[:LOCATED_AT]->(s:Site)
WITH c, count(DISTINCT s) AS site_count, sum(f.open_findings) AS open_findings, sum(f.findings) AS findings
WHERE site_count >= $min_sites
RETURN c.id AS cause,
       site_count,
       COLLECT {
         MATCH (c)<-[:DIAGNOSES]-(:Rule)<-[:FLAGGED_BY]-(:Building)-[:LOCATED_AT]->(s:Site)
         RETURN DISTINCT s.id AS site ORDER BY site LIMIT 100
       } AS sites,
       COLLECT {
         MATCH (c)<-[:DIAGNOSES]-(r:Rule)<-[g:FLAGGED_BY]-(b:Building)-[:LOCATED_AT]->(s:Site)
         WITH s, b, r, g ORDER BY r.id
         WITH s, b, collect(r.id) AS by, sum(g.findings) AS seen, sum(g.open_findings) AS still_open
         RETURN {site: s.id, building: b.id, rules: by, findings: seen, open_findings: still_open} AS place
         ORDER BY place.site, place.building LIMIT 1000
       } AS places,
       COLLECT { MATCH (c)<-[:DIAGNOSES]-(r:Rule) RETURN r.id ORDER BY r.id LIMIT 100 } AS rules,
       open_findings,
       findings,
       COLLECT {
         MATCH (c)<-[:ADDRESSES]-(i:Intervention)-[:VERIFIED_BY]->(o:MeasuredOutcome),
               (i)-[:APPLIED_TO]->(b:Building)-[:LOCATED_AT]->(s:Site)
         RETURN {intervention: i.id, site: s.id, building: b.id, verdict: o.verdict, saved_kwh: o.saved_kwh_elec} AS fix
         ORDER BY fix.intervention LIMIT 100
       } AS measured_fixes
ORDER BY site_count DESC, open_findings DESC, findings DESC, cause
LIMIT $limit
