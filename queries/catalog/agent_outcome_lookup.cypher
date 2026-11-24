// ---
// id: agent_outcome_lookup
// title: M&V Outcomes of the given interventions, exactly as recorded
// description: >
//   Lets the harness attach a measured result to any finding that cites an intervention,
//   copied from the Outcome node (verdict, reason, unit, interval, impact factors) so the
//   Diagnosis never restates a measured saving in the model's own words or arithmetic.
// audience: harness
// params:
//   ids: Intervention ids.
// returns:
//   intervention: Intervention id.
//   outcome: Outcome id.
//   verdict: M&V verdict, or null on an Outcome written before verdicts existed.
//   verdict_reason: Why, in one sentence.
//   unit: Unit of saved_kwh, ci_low and ci_high.
//   saved_kwh: Avoided energy over the reporting period.
//   ci_low: Lower bound of the interval.
//   ci_high: Upper bound of the interval.
//   confidence: Confidence level of the interval.
//   simulated: True when the data are simulated.
//   impact_assumptions: The conversion factors behind any electricity, CO2 or QAR figure.
// ---
UNWIND $ids AS id
MATCH (i:Intervention {id: id})-[:VERIFIED_BY]->(o:Outcome)
RETURN i.id AS intervention,
       o.id AS outcome,
       o.verdict AS verdict,
       o.verdict_reason AS verdict_reason,
       o.unit AS unit,
       o.saved_kwh AS saved_kwh,
       o.ci_low AS ci_low,
       o.ci_high AS ci_high,
       o.confidence AS confidence,
       o.simulated AS simulated,
       o.impact_assumptions AS impact_assumptions
ORDER BY intervention
LIMIT 100
