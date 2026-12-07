// ---
// id: command_withdraw
// title: Undo an approval
// description: >
//   A person withdraws the approval in force on an approved card: a Decision D-<command id> of
//   kind withdraw DECIDES the card and SUPERSEDES the approval, which stays in the graph, as does
//   the work order it authorised (another card may share it). The card is new again: it needs a
//   decision, and the next approval or dismissal supersedes this withdrawal, so the card keeps one
//   decision in force at the head of its chain. A card that is not approved returns no row
//   (refused). Applying the same command again changes nothing and returns the same row.
// commands: [withdraw]
// params:
//   id: STRING. The command id.
//   target: STRING. The card id.
//   role: STRING. The role that withdraws.
//   at: STRING. When, as an instant with an offset.
//   reason: STRING. Why.
// returns:
//   decision: The decision id.
//   card: The card id.
//   state: The card's state after the write.
//   supersedes: The approval it supersedes.
// ---
MATCH (c:InboxItem {id: $target})<-[:DECIDES]-(a:Decision {kind: 'approve'})
WHERE NOT EXISTS { MATCH (x:Decision)-[:SUPERSEDES]->(a) WHERE x.id <> 'D-' + $id }
OPTIONAL MATCH (prior:Decision {id: 'D-' + $id})
WITH c, a, prior
WHERE (prior IS NULL AND c.state = 'approved')
   OR (prior.kind = 'withdraw' AND EXISTS { MATCH (prior)-[:SUPERSEDES]->(a) })
MERGE (d:Decision {id: 'D-' + $id})
  ON CREATE SET d:Addressable, d.primary_label = 'Decision', d.kind = 'withdraw', d.role = $role,
                d.at = datetime($at), d.command_id = $id, d.reason = $reason, d.work_order = a.work_order
MERGE (d)-[:DECIDES]->(c)
MERGE (d)-[:SUPERSEDES]->(a)
WITH c, d, a, prior IS NULL AS applies
SET c.state = CASE WHEN applies THEN 'new' ELSE c.state END,
    c.updated_at = CASE WHEN applies THEN d.at ELSE c.updated_at END
RETURN d.id AS decision, c.id AS card, c.state AS state, a.id AS supersedes
