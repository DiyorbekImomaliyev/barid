// ---
// id: agent_ledger_accuracy
// title: How often the agent's judgments held up, per model
// description: >
//   Closes the loop of the judgment ledger. For each model: how many judgments it made, how
//   many a person approved, and, of those whose intervention M&V has graded through an
//   Outcome, how many were verified (with and without a Guideline 14 compliant baseline),
//   inconclusive or refuted. The grade is M&V's own verdict, copied onto the judgment by
//   `barid agent grade`; nothing here re-derives it. Estimated and measured energy are summed
//   over graded judgments only, both in kWh thermal (chilled-water savings). A graded judgment
//   whose estimate gave no number for it is counted as not quantified, never summed as 0.
// params:
//   model: Model id, or null for every model.
// returns:
//   model: Model that made the judgments.
//   judgments: Judgments recorded.
//   approved: Judgments a person approved (including graded ones).
//   graded: Judgments with an M&V verdict.
//   verified: Graded verified, with or without a compliant baseline.
//   verified_g14: Graded verified with a Guideline 14 compliant baseline.
//   inconclusive: Graded inconclusive (the interval includes zero).
//   refuted: Graded refuted (energy use increased).
//   accuracy: verified / graded, or null before any grade.
//   quantified: Graded judgments with a saving estimate quantified for them.
//   not_quantified: Graded judgments without one (the estimate was not quantified for them or
//     not estimable, or none was cited); none of them adds to estimated_kwh.
//   estimated_kwh: Sum of the quantified estimates of graded judgments, kWh thermal, or null
//     when none is quantified.
//   measured_kwh: Sum of the measured savings of graded judgments, kWh thermal, or null when
//     none is measured.
// ---
MATCH (j:Judgment)
WHERE $model IS NULL OR j.model = $model
WITH j.model AS model,
     count(j) AS judgments,
     count(CASE WHEN j.approved_by IS NOT NULL THEN 1 END) AS approved,
     count(CASE WHEN j.outcome_verdict IS NOT NULL THEN 1 END) AS graded,
     count(CASE WHEN j.outcome_verdict IN ['verified', 'verified_not_g14_compliant'] THEN 1 END) AS verified,
     count(CASE WHEN j.outcome_verdict = 'verified' THEN 1 END) AS verified_g14,
     count(CASE WHEN j.outcome_verdict = 'inconclusive' THEN 1 END) AS inconclusive,
     count(CASE WHEN j.outcome_verdict = 'increased' THEN 1 END) AS refuted,
     count(CASE WHEN j.outcome_verdict IS NOT NULL AND j.estimated_kwh IS NOT NULL THEN 1 END) AS quantified,
     count(CASE WHEN j.outcome_verdict IS NOT NULL AND j.estimated_kwh IS NULL THEN 1 END) AS not_quantified,
     count(CASE WHEN j.outcome_verdict IS NOT NULL AND j.measured_kwh IS NOT NULL THEN 1 END) AS measured,
     sum(CASE WHEN j.outcome_verdict IS NOT NULL THEN coalesce(j.estimated_kwh, 0.0) ELSE 0.0 END) AS estimated_kwh,
     sum(CASE WHEN j.outcome_verdict IS NOT NULL THEN coalesce(j.measured_kwh, 0.0) ELSE 0.0 END) AS measured_kwh
RETURN model,
       judgments,
       approved,
       graded,
       verified,
       verified_g14,
       inconclusive,
       refuted,
       CASE WHEN graded = 0 THEN null ELSE round(toFloat(verified) / graded, 3) END AS accuracy,
       quantified,
       not_quantified,
       CASE WHEN quantified = 0 THEN null ELSE round(estimated_kwh, 1) END AS estimated_kwh,
       CASE WHEN measured = 0 THEN null ELSE round(measured_kwh, 1) END AS measured_kwh
ORDER BY model
LIMIT 50
