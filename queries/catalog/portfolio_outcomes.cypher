// ---
// id: portfolio_outcomes
// title: Which site's fix measured best
// description: >
//   On a portfolio store: every intervention whose saving was measured, at any site, verified
//   ones first and then by the electricity it saved over its reporting period, with the cause it
//   was applied against and how far to trust the number. saved_kwh is electricity (a chilled-water
//   saving restated as plant electricity at the outcome's own factor); saved_metered is the saving
//   in the meter's unit. Quote the verdict and `simulated` with every number: a simulated saving
//   is not a measured one, and a saving whose verdict is not `verified` is not a compliant result.
// params:
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of outcomes to return.
// returns:
//   site: Site id.
//   building: Building id the intervention was applied in.
//   intervention: Intervention id, the same as in the site store.
//   kind: What kind of fix it was.
//   started: The day it took effect.
//   causes: Causes it was applied against, at most 10.
//   verdict: verified, verified_not_g14_compliant, inconclusive or increased.
//   simulated: True when the data are simulated.
//   saved_kwh: Electricity avoided over the reporting period, kWh.
//   ci_low_kwh: Lower bound of that saving's interval, kWh of electricity.
//   ci_high_kwh: Upper bound of that saving's interval, kWh of electricity.
//   saved_pct: The saving as a share of the adjusted baseline, percent.
//   saved_metered: The saving in the meter's own unit.
//   unit: That unit (kWh_th for chilled water, kWh for electricity).
//   reporting_start: First day of the reporting period.
//   reporting_end: Last day of the reporting period.
//   whole_building_verdict: The verdict when the saving is measured again on the whole-building meter, or null.
// ---
MATCH (i:Intervention)-[:VERIFIED_BY]->(o:MeasuredOutcome)
MATCH (i)-[:APPLIED_TO]->(b:Building)-[:LOCATED_AT]->(s:Site)
RETURN s.id AS site,
       b.id AS building,
       i.id AS intervention,
       i.kind AS kind,
       toString(i.start) AS started,
       COLLECT { MATCH (i)-[:ADDRESSES]->(c:Cause) RETURN c.id ORDER BY c.id LIMIT 10 } AS causes,
       o.verdict AS verdict,
       o.simulated AS simulated,
       o.saved_kwh_elec AS saved_kwh,
       o.ci_low_cal_elec AS ci_low_kwh,
       o.ci_high_cal_elec AS ci_high_kwh,
       o.saved_pct AS saved_pct,
       o.saved_kwh AS saved_metered,
       o.unit AS unit,
       o.reporting_start AS reporting_start,
       o.reporting_end AS reporting_end,
       o.whole_building_verdict AS whole_building_verdict
ORDER BY o.verdict = 'verified' DESC, saved_kwh DESC, intervention
LIMIT $limit
