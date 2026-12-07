// ---
// id: web_today_outcome
// title: What has been measured for one inbox card, its own work order and earlier fixes on the same place
// description: >
//   One row per work order that bears on the card's Measured stage: the card's own work order
//   first (when it exists), then every other work order applied to what the finding is on or to
//   one of the card's zones, latest result first. A work order with an M&V outcome carries it:
//   the verdict as the store recorded it with its reason, the saving in kWh of electricity with
//   its interval (the placebo-calibrated one when the store has it), the reporting period and
//   the meter. The calibrated interval in electricity is the one the outcome stores (M&V converts
//   it once, and the measurement report prints the same figures); an outcome without one has its
//   interval converted at the outcome's own ratio, as the inbox converts it. A work order whose M&V plan has been frozen carries the plan too, measured or
//   not: when it was frozen, its version, window and model, and the meter that bounds it
//   (BOUNDED_BY), so an approved fix says what it is being measured on before any result.
// params:
//   card: Card id.
// returns:
//   own: True for the card's own work order.
//   work_order: The work order (id, title, status, applied_from).
//   outcome: The M&V outcome, or null while nothing has been measured.
//   plan: The frozen M&V plan (version, frozen_at, start, window, model, meter), or null before one is frozen.
// ---
MATCH (c:InboxItem {id: $card})-[:RAISED_FOR]->(f:Finding)
OPTIONAL MATCH (f)-[:ON]->(unit)
OPTIONAL MATCH (mine:Intervention {id: c.work_order})
OPTIONAL MATCH (other:Intervention)-[:APPLIED_TO]->(target)
WHERE other.id <> c.work_order AND (target = unit OR target.id IN coalesce(c.zones, []))
WITH c, mine, collect(DISTINCT other) AS others
UNWIND CASE WHEN mine IS NULL THEN others ELSE [mine] + others END AS w
OPTIONAL MATCH (w)-[:VERIFIED_BY]->(o:Outcome)
WITH c, w, o,
     CASE WHEN o IS NULL OR o.saved_kwh = 0 THEN null ELSE o.saved_kwh_elec / o.saved_kwh END AS to_elec,
     COLLECT { MATCH (w)-[:BOUNDED_BY]->(m:Meter) RETURN m.id ORDER BY m.id LIMIT 1 }[0] AS bounded_by
RETURN w.id = c.work_order AS own,
       {id: w.id, title: w.title, status: w.status, applied_from: toString(w.start)} AS work_order,
       CASE WHEN o IS NULL THEN null
         ELSE {id: o.id, verdict: o.verdict, verdict_reason: o.verdict_reason,
               kwh: o.saved_kwh_elec,
               low: coalesce(o.ci_low_cal_elec, round(o.ci_low * to_elec, 1)),
               high: coalesce(o.ci_high_cal_elec, round(o.ci_high * to_elec, 1)),
               calibrated: o.ci_low_cal IS NOT NULL, level_pct: round(o.confidence * 100),
               qar: round(o.saved_kwh_elec * o.tariff_qar_per_kwh), saved_pct: round(o.saved_pct, 1),
               reporting_start: toString(o.reporting_start), reporting_end: toString(o.reporting_end),
               meter: o.meter, meets_g14: o.baseline_meets_g14, true_in_interval: o.true_in_interval,
               simulated: coalesce(o.simulated, false)}
       END AS outcome,
       CASE WHEN w.plan_frozen_at IS NULL AND w.mv_plan_version IS NULL THEN null
         ELSE {version: w.mv_plan_version, frozen_at: toString(w.plan_frozen_at), start: toString(w.start),
               window: w.mv_window, model: w.mv_model, meter: bounded_by}
       END AS plan
ORDER BY own DESC, outcome.reporting_end DESC, work_order.id
LIMIT 50
