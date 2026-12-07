// ---
// id: mv_outcomes
// title: Verified savings and how far to trust them
// description: >
//   Every intervention with a verified Outcome, newest reporting period first: the machine
//   verdict and its reason, the avoided energy in the meter's own unit with its confidence
//   interval, the baseline's ASHRAE Guideline 14 fitness, and what the saving is worth as
//   plant electricity, CO2 and illustrative money (with the factors used). Quote the verdict,
//   the unit and `simulated` with every number: a chilled-water saving is thermal energy, a
//   saving whose verdict is not `verified` is not a compliant result, and a simulated saving
//   is not a measured one. Field meanings and units: barid.mv.outcome.OUTCOME_CONTRACT.
// params:
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of outcomes to return.
// returns:
//   intervention: Intervention id.
//   action: What was done.
//   status: Intervention status.
//   applied_to: Entities the intervention was applied to, at most 1000.
//   verdict: verified, verified_not_g14_compliant, inconclusive or increased.
//   verdict_reason: Why, in one sentence.
//   simulated: True when the data are simulated.
//   meter: Meter the saving is measured on (MEASURED_ON).
//   meter_kind: chilledwater or electricity.
//   unit: Unit of saved_kwh, ci_low and ci_high (kWh_th or kWh).
//   saved_kwh: Avoided energy over the reporting period, in unit.
//   saved_pct: Avoided energy as a share of the adjusted baseline, percent.
//   ci_low: Lower bound of the interval, in unit.
//   ci_high: Upper bound of the interval, in unit.
//   confidence: Confidence level of the interval.
//   reporting_start: First day of the reporting period.
//   reporting_end: Last day of the reporting period.
//   cv_rmse: Baseline CV(RMSE) percent, n - p.
//   nmbe: Baseline NMBE percent, n - p.
//   baseline_meets_g14: Baseline within the Guideline 14 hourly limits.
//   fsu_68: Fractional savings uncertainty at 68 % (Guideline 14 asks below 0.5).
//   r2: Baseline coefficient of determination.
//   n_baseline: Baseline hours used.
//   n_reporting: Reporting hours used.
//   n_params: Baseline model parameters p (the p of n - p).
//   selected_baseline: Name of the baseline model recorded, e.g. 'Calendar-aware TOWT + humidity'.
//   baseline_kwh: Adjusted baseline, the model projected over the reporting period, in unit.
//   actual_kwh: Metered energy over the same reporting hours, in unit.
//   option: IPMVP option of the frozen plan, B (the unit's meter) or C (whole building).
//   whole_building_meter: The building's own meter the saving was measured on as well, when M&V tried it, or null.
//   whole_building_verdict: The verdict on the building's own meter (verified, verified_not_g14_compliant, inconclusive or increased), when M&V tried it.
//   whole_building_verdict_reason: Why, in one sentence, or null.
//   saved_kwh_elec: Plant (or metered) electricity avoided, kWh.
//   saved_tco2: CO2 avoided, tonnes.
//   saved_qar: Illustrative value of the electricity avoided at the tariff, QAR (derived here, not stored).
//   impact_assumptions: The conversion factors and their sources.
//   method: Baseline and uncertainty method.
// ---
MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome)
OPTIONAL MATCH (o)-[:MEASURED_ON]->(m:Meter)
RETURN i.id AS intervention,
       i.action AS action,
       i.status AS status,
       COLLECT { MATCH (i)-[:APPLIED_TO]->(e) RETURN e.id LIMIT 1000 } AS applied_to,
       o.verdict AS verdict,
       o.verdict_reason AS verdict_reason,
       o.simulated AS simulated,
       m.id AS meter,
       o.meter_kind AS meter_kind,
       o.unit AS unit,
       o.saved_kwh AS saved_kwh,
       o.saved_pct AS saved_pct,
       coalesce(o.ci_low_cal, o.ci_low) AS ci_low,
       coalesce(o.ci_high_cal, o.ci_high) AS ci_high,
       o.confidence AS confidence,
       o.reporting_start AS reporting_start,
       o.reporting_end AS reporting_end,
       o.cv_rmse AS cv_rmse,
       o.nmbe AS nmbe,
       o.baseline_meets_g14 AS baseline_meets_g14,
       o.fsu_68 AS fsu_68,
       o.r2 AS r2,
       o.n_baseline AS n_baseline,
       o.n_reporting AS n_reporting,
       o.n_params AS n_params,
       o.selected_baseline AS selected_baseline,
       o.baseline_kwh AS baseline_kwh,
       o.actual_kwh AS actual_kwh,
       o.option AS option,
       o.whole_building_meter AS whole_building_meter,
       o.whole_building_verdict AS whole_building_verdict,
       o.whole_building_verdict_reason AS whole_building_verdict_reason,
       o.saved_kwh_elec AS saved_kwh_elec,
       o.saved_tco2 AS saved_tco2,
       round(o.saved_kwh_elec * o.tariff_qar_per_kwh) AS saved_qar,
       o.impact_assumptions AS impact_assumptions,
       o.method AS method
ORDER BY o.reporting_end DESC, intervention
LIMIT $limit
