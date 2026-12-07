// ---
// id: command_approve
// title: Approve a card's recommended action
// description: >
//   A person approves the card: a Decision D-<command id> DECIDES the card and AUTHORISES the
//   work order, which is the card's proposal unless the command names another. An existing work
//   order moves from proposed to approved; a new one carries the command's action (or the card's)
//   and is applied to what the card's findings are on (every room of a card that groups them,
//   through its RAISED_FOR and COVERS edges). The work order's M&V plan is frozen at the first
//   approval. Only a new or suppressed card can be approved; on a card whose approval was
//   withdrawn, the new decision SUPERSEDES that withdrawal. Applying the same command again
//   changes nothing and returns the same row; a different command reusing its id returns no row.
//   No row means refused.
// commands: [approve]
// params:
//   id: STRING. The command id.
//   target: STRING. The card id.
//   role: STRING. The role that approves.
//   at: STRING. When, as an instant with an offset.
//   reason: STRING or null. Free text.
//   work_order: STRING or null. A work order other than the card's proposal.
//   action: STRING or null. What a new work order carries out; default the card's action.
// returns:
//   decision: The decision id.
//   card: The card id.
//   state: The card's state after the write.
//   work_order: The work order the decision authorises.
// ---
MATCH (c:InboxItem {id: $target})-[:RAISED_FOR]->(f:Finding)
OPTIONAL MATCH (prior:Decision {id: 'D-' + $id})
WITH c, f, prior
WHERE (prior IS NULL AND c.state IN ['new', 'suppressed'])
   OR (prior.kind = 'approve' AND EXISTS { MATCH (prior)-[:DECIDES]->(c) })
MERGE (d:Decision {id: 'D-' + $id})
  ON CREATE SET d:Addressable, d.primary_label = 'Decision', d.kind = 'approve', d.role = $role,
                d.at = datetime($at), d.command_id = $id, d.reason = $reason,
                d.work_order = coalesce($work_order, c.work_order)
MERGE (d)-[:DECIDES]->(c)
MERGE (w:Intervention {id: d.work_order})
  ON CREATE SET w:Addressable, w.primary_label = 'Intervention', w.status = 'approved',
                w.action = coalesce($action, c.recommended_action), w.proposed_by = c.id
  ON MATCH SET w.status = CASE WHEN w.status = 'proposed' THEN 'approved' ELSE w.status END
SET w.plan_frozen_at = coalesce(w.plan_frozen_at, d.at)
MERGE (d)-[:AUTHORISES]->(w)
WITH c, d, w, prior IS NULL AS applies,
     CASE WHEN w.proposed_by = c.id THEN [(c)-[:RAISED_FOR|COVERS]->(:Finding)-[:ON]->(x) | x] ELSE [] END
       AS applied_to
FOREACH (x IN applied_to | MERGE (w)-[:APPLIED_TO]->(x))
// The withdrawal in force, if the card's approval was undone: this decision supersedes it.
FOREACH (undone IN CASE WHEN applies THEN COLLECT {
    MATCH (c)<-[:DECIDES]-(u:Decision {kind: 'withdraw'}) WHERE NOT EXISTS { MATCH (:Decision)-[:SUPERSEDES]->(u) }
    RETURN u LIMIT 1 } ELSE [] END |
  MERGE (d)-[:SUPERSEDES]->(undone))
SET c.state = CASE WHEN applies THEN 'approved' ELSE c.state END,
    c.updated_at = CASE WHEN applies THEN d.at ELSE c.updated_at END
RETURN d.id AS decision, c.id AS card, c.state AS state, w.id AS work_order
