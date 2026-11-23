// ---
// id: mv_outcomes
// title: Verified savings and how far to trust them
// description: >
//   Every intervention with a verified Outcome, newest reporting period first: the avoided
//   energy with its confidence interval, whether the baseline met the ASHRAE Guideline 14
//   hourly limits, the fractional savings uncertainty, the method, and whether the numbers
//   are simulated. Use it before quoting a saving: a saving whose baseline fails Guideline
//   14, or whose interval spans zero, is not established.
// params:
//   limit: Maximum number of outcomes to return.
// returns:
//   intervention: Intervention id.
//   action: What was done.
//   status: Intervention status.
//   applied_to: Entities the intervention was applied to.
//   saved_kwh: Avoided energy over the reporting period.
//   saved_pct: Avoided energy as a share of the adjusted baseline.
//   ci_low: Lower bound of the interval.
//   ci_high: Upper bound of the interval.
//   confidence: Confidence level of the interval.
//   cv_rmse: Baseline CV(RMSE) %, n - p.
//   nmbe: Baseline NMBE %, n - p.
//   baseline_meets_g14: Baseline within the Guideline 14 hourly limits.
//   fsu_68: Fractional savings uncertainty at 68 % (Guideline 14 asks below 0.5).
//   interval_excludes_zero: True when the whole interval is a saving.
//   simulated: True when the data are simulated.
//   method: Baseline and uncertainty method.
// ---
MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome)
RETURN i.id AS intervention,
       i.action AS action,
       i.status AS status,
       COLLECT { MATCH (i)-[:APPLIED_TO]->(e) RETURN e.id } AS applied_to,
       o.saved_kwh AS saved_kwh,
       o.saved_pct AS saved_pct,
       o.ci_low AS ci_low,
       o.ci_high AS ci_high,
       o.confidence AS confidence,
       o.cv_rmse AS cv_rmse,
       o.nmbe AS nmbe,
       o.baseline_meets_g14 AS baseline_meets_g14,
       o.fsu_68 AS fsu_68,
       o.ci_low > 0 AS interval_excludes_zero,
       o.simulated AS simulated,
       o.method AS method
ORDER BY o.reporting_end DESC, intervention
LIMIT $limit
