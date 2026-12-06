// ---
// id: portfolio_rule_waste
// title: Which rule wastes the most across the sites
// description: >
//   On a portfolio store: every rule that found something in any building of any site, ranked by
//   the electricity a year its open findings' cards price if they continue, then by its open
//   findings. The kWh is plant and building electricity, an estimate from simulated data; a rule
//   whose open cards carry no estimate has null, which is not zero, and a rule with nothing open
//   has nothing to price. Sums are taken in tenths of a kWh, so the order the edges are read in
//   cannot change a total.
// params:
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rules to return.
// returns:
//   rule: Rule id, the same in every site store that runs it.
//   title: What the rule checks.
//   safety_floor: True when its findings may be ranked lower but never suppressed.
//   causes: What its findings are diagnosed as, at most 10.
//   sites: Sites where it found something, at most 100.
//   open_in: Buildings where it has open findings, at most 1000.
//   open_findings: Its open findings, summed over buildings.
//   findings: All its findings, summed over buildings.
//   open_kwh_per_year: Electricity a year its open findings' priced cards add up to, kWh, or null.
// ---
MATCH (r:Rule)<-[f:FLAGGED_BY]-(:Building)
WITH r, sum(f.open_findings) AS open_findings, sum(f.findings) AS findings,
     sum(toInteger(round(coalesce(f.open_kwh_per_year, 0.0) * 10))) AS tenths,
     count(f.open_kwh_per_year) AS priced
RETURN r.id AS rule,
       r.title AS title,
       r.safety_floor AS safety_floor,
       COLLECT { MATCH (r)-[:DIAGNOSES]->(c:Cause) RETURN c.id ORDER BY c.id LIMIT 10 } AS causes,
       COLLECT {
         MATCH (r)<-[:FLAGGED_BY]-(:Building)-[:LOCATED_AT]->(s:Site)
         RETURN DISTINCT s.id AS site ORDER BY site LIMIT 100
       } AS sites,
       COLLECT {
         MATCH (r)<-[g:FLAGGED_BY]-(b:Building) WHERE g.open_findings > 0
         RETURN b.id ORDER BY b.id LIMIT 1000
       } AS open_in,
       open_findings,
       findings,
       CASE WHEN priced = 0 THEN null ELSE tenths / 10.0 END AS open_kwh_per_year
ORDER BY coalesce(open_kwh_per_year, -1.0) DESC, open_findings DESC, rule
LIMIT $limit
