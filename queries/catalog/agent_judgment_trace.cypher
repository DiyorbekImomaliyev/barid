// ---
// id: agent_judgment_trace
// title: One judgment's full trail, from claim to measured outcome
// description: >
//   Everything the ledger holds about one judgment: the claim with its model, prompt hash,
//   session, rule-derived severity and the date it is as of (the last day of the store it was
//   made on, while created_at is when it was recorded); the entities it is about; the query runs that evidence
//   it (catalogue id, parameters, row count and digest); how its saving estimate reads for it
//   (quantified, repeat, outside, not quantified or not estimable); the intervention it
//   recommends, if it proposes a measure, who approved it and when it was applied; and the M&V
//   Outcome that grades it, with its verdict and impact factors exactly as M&V recorded them.
//   The grade is read along the path Judgment -RECOMMENDS-> Intervention -VERIFIED_BY->
//   Outcome (the judgment's outcome_verdict, grade_basis, measured_kwh and measured_unit are
//   the Outcome's verdict, verdict_reason, saved_kwh and unit), so a verdict M&V revises reads
//   as revised; graded_at is when `barid agent grade` last recorded the grade on the judgment.
//   Of several recommended interventions, the last measured one in id order is shown.
// params:
//   judgment: Judgment id.
// returns:
//   judgment: The judgment's properties, including saving_status, saving_note and as_of, and its grade read from the Outcome.
//   about: Entities it is about [{id, label}], at most 100.
//   evidence: Query runs [{id, query_id, params_json, row_count, rows_hash, at}], at most 100.
//   intervention: The recommended intervention, or null.
//   applied_to: Ids the intervention is applied to, at most 1000.
//   outcome: The M&V Outcome of the intervention, or null.
// ---
MATCH (j:Judgment {id: $judgment})
WITH j, COLLECT {
       MATCH (j)-[:RECOMMENDS]->(i:Intervention)
       RETURN i ORDER BY EXISTS { MATCH (i)-[:VERIFIED_BY]->(:Outcome) } DESC, i.id DESC LIMIT 1
     }[0] AS i
OPTIONAL MATCH (i)-[:VERIFIED_BY]->(o:Outcome)
WITH j, i, o ORDER BY o.id DESC LIMIT 1
RETURN j {.id, .model, .claim, .confidence, .status, .prompt_hash, .session, .question, .severity,
          .severity_level, .estimate_id, .saving_status, .saving_note, .estimated_kwh, .estimated_kwh_low,
          .estimated_kwh_high, .approved_by, .simulated,
          measured_kwh: o.saved_kwh, measured_unit: o.unit, outcome_verdict: o.verdict, grade_basis: o.verdict_reason,
          as_of: toString(j.as_of), created_at: toString(j.created_at), approved_at: toString(j.approved_at),
          graded_at: toString(j.graded_at)} AS judgment,
       COLLECT { MATCH (j)-[:ABOUT]->(x) RETURN {id: x.id, label: x.primary_label} ORDER BY x.id LIMIT 100 } AS about,
       COLLECT {
         MATCH (j)-[:EVIDENCED_BY]->(q:QueryRun)
         RETURN q {.id, .query_id, .params_json, .row_count, .rows_hash, at: toString(q.at)} ORDER BY q.id LIMIT 100
       } AS evidence,
       CASE WHEN i IS NULL THEN null ELSE i {.id, .action, .status, .measure, .saving_status, .estimated_kwh, .approved_by,
         approved_at: toString(i.approved_at), applied_on: toString(i.applied_on), .proposal} END AS intervention,
       COLLECT { MATCH (i)-[:APPLIED_TO]->(t) RETURN t.id ORDER BY t.id LIMIT 1000 } AS applied_to,
       CASE WHEN o IS NULL THEN null ELSE o {.id, .verdict, .verdict_reason, .unit, .saved_kwh, .saved_pct,
         .ci_low, .ci_high, .confidence, .baseline_meets_g14, .simulated, .saved_kwh_elec, .saved_tco2,
         saved_qar: round(o.saved_kwh_elec * o.tariff_qar_per_kwh), .impact_assumptions, .method} END AS outcome
LIMIT 1
