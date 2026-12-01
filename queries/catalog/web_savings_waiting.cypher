// ---
// id: web_savings_waiting
// title: Approved fixes that have not been measured yet
// description: >
//   One row per approved work order with no Outcome yet, with what it was raised for, what it is
//   applied to and, when a plan has been frozen on it, what will be measured and over which window.
// params:
//   limit: Maximum number of work orders to return.
// returns:
//   intervention: The work order id.
//   title: What the work is, as the card that raised it says.
//   applied_to: What it is applied to, at most 5 names.
//   plan: The frozen plan (version, window, model), or null fields before it is frozen.
// ---
MATCH (i:Intervention {status: 'approved'})
WHERE NOT (i)-[:VERIFIED_BY]->(:Outcome)
OPTIONAL MATCH (c:InboxItem {work_order: i.id})
OPTIONAL MATCH (i)-[:BOUNDED_BY]->(bm:Meter)
OPTIONAL MATCH (i)-[:APPLIED_TO]->(t)
WITH i, bm, min(c.title) AS card, collect(DISTINCT coalesce(t.name, t.id))[..5] AS applied
RETURN i.id AS intervention,
       coalesce(i.title, card, i.id) AS title,
       applied AS applied_to,
       {version: i.mv_plan_version, digest: i.mv_plan_digest, window: i.mv_window, model: i.mv_model,
        meter: bm.id, start: toString(i.start)} AS plan
ORDER BY intervention
LIMIT $limit
