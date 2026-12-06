// ---
// id: web_savings_outcomes
// title: What each measured fix saved, with the plan it was measured on
// description: >
//   One row per fix that has been measured, newest reporting period first: the saving in kWh of
//   electricity with the placebo-calibrated interval, the share of the meter's cooling, the verdict
//   and its reason, the same measurement at the whole-building meter, the stricter interval from real
//   meters with its flags, and the plan frozen on the fix at approval. Each meter comes with the
//   name of what it meters.
// params:
//   limit: Maximum number of fixes to return.
// returns:
//   intervention: Intervention id.
//   title: What was done, in a few words.
//   outcome: The measured figures as the Outcome records them, every energy figure in kWh of electricity.
//   meter: The meter the saving is measured on (id, kind, what it meters).
//   whole_building: The same measurement at the whole-building meter.
//   plan: The plan frozen at approval.
// ---
MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome)
OPTIONAL MATCH (o)-[:MEASURED_ON]->(m:Meter)
OPTIONAL MATCH (m)-[:METERS]->(t)
OPTIONAL MATCH (w:Meter {id: o.whole_building_meter})-[:METERS]->(wt)
WITH i, o, m, t, w, wt,
     CASE WHEN o.saved_kwh = 0 THEN null ELSE o.saved_kwh_elec / o.saved_kwh END AS to_elec
RETURN i.id AS intervention,
       coalesce(i.title, i.id) AS title,
       {saved_kwh_elec: o.saved_kwh_elec, ci_low_cal_elec: o.ci_low_cal_elec, ci_high_cal_elec: o.ci_high_cal_elec,
        saved_pct: o.saved_pct, verdict: o.verdict, verdict_reason: o.verdict_reason, window: o.window,
        reporting_start: toString(o.reporting_start), reporting_end: toString(o.reporting_end),
        simulated: coalesce(o.simulated, false), plan_version: o.plan_version, plan_digest: o.plan_digest,
        calibration_set: o.calibration_set, calibration_coverage_pct: o.calibration_coverage_pct, n_calibration: o.n_calibration,
        calibration_report: o.calibration_report, saved_qar: round(o.saved_kwh_elec * o.tariff_qar_per_kwh),
        tariff_qar_per_kwh: o.tariff_qar_per_kwh,
        ci_low_real: round(o.ci_low_real * to_elec, 1), ci_high_real: round(o.ci_high_real * to_elec, 1),
        real_includes_zero: o.real_includes_zero} AS outcome,
       {id: m.id, kind: m.kind, target: t.name, target_kind: t.primary_label} AS meter,
       {id: w.id, target: wt.name, target_kind: wt.primary_label, saved_kwh: round(o.whole_building_saved_kwh * to_elec, 1),
        saved_pct: o.whole_building_saved_pct, ci_low_cal: round(o.whole_building_ci_low_cal * to_elec, 1),
        ci_high_cal: round(o.whole_building_ci_high_cal * to_elec, 1), verdict: o.whole_building_verdict,
        verdict_reason: o.whole_building_verdict_reason, ci_low_real: round(o.whole_building_ci_low_real * to_elec, 1),
        ci_high_real: round(o.whole_building_ci_high_real * to_elec, 1), real_includes_zero: o.whole_building_real_includes_zero} AS whole_building,
       {version: i.mv_plan_version, digest: i.mv_plan_digest, frozen_at: toString(i.plan_frozen_at), window: i.mv_window,
        model: i.mv_model, features: i.mv_features, interval_method: i.mv_interval_method, calibration: i.mv_calibration,
        json: i.mv_plan} AS plan
ORDER BY o.saved_kwh_elec DESC, intervention
LIMIT $limit
