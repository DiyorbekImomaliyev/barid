// ---
// id: mv_unverified_interventions
// title: Interventions still waiting for verification
// description: >
//   Interventions with no Outcome yet, with the Judgment that recommended each one and the
//   entities it was applied to. The M&V to-do list: each needs a baseline window before it
//   and a reporting window after it before `barid mv verify` can say what it saved.
// params:
//   limit: Maximum number of interventions to return.
// returns:
//   intervention: Intervention id.
//   action: What was done.
//   status: Intervention status.
//   recommended_by: Judgments that recommended it, at most 100.
//   applied_to: Entities it was applied to, at most 1000.
// ---
MATCH (i:Intervention)
WHERE NOT (i)-[:VERIFIED_BY]->(:Outcome)
RETURN i.id AS intervention,
       i.action AS action,
       i.status AS status,
       COLLECT { MATCH (j:Judgment)-[:RECOMMENDS]->(i) RETURN j.id LIMIT 100 } AS recommended_by,
       COLLECT { MATCH (i)-[:APPLIED_TO]->(e) RETURN e.id LIMIT 1000 } AS applied_to
ORDER BY intervention
LIMIT $limit
