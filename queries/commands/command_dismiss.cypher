// ---
// id: command_dismiss
// title: Dismiss a card with a reason from the pick-list
// description: >
//   A person dismisses the card: a Decision D-<command id> of kind dismiss DECIDES it, with a
//   reason code (expected_use, already_fixed, wrong, not_now) and optional free text. A command
//   without a pick-list code, or on a card that is not new or suppressed, returns no row
//   (refused); on a card whose approval was withdrawn, the dismissal SUPERSEDES that withdrawal.
//   Applying the same command again changes nothing and returns the same row.
// commands: [dismiss]
// params:
//   id: STRING. The command id.
//   target: STRING. The card id.
//   role: STRING. The role that dismisses.
//   at: STRING. When, as an instant with an offset.
//   reason_code: STRING. expected_use, already_fixed, wrong or not_now.
//   reason: STRING or null. Free text.
// returns:
//   decision: The decision id.
//   card: The card id.
//   state: The card's state after the write.
// ---
MATCH (c:InboxItem {id: $target})
OPTIONAL MATCH (prior:Decision {id: 'D-' + $id})
WITH c, prior
WHERE $reason_code IN ['expected_use', 'already_fixed', 'wrong', 'not_now']
  AND ((prior IS NULL AND c.state IN ['new', 'suppressed'])
       OR (prior.kind = 'dismiss' AND EXISTS { MATCH (prior)-[:DECIDES]->(c) }))
MERGE (d:Decision {id: 'D-' + $id})
  ON CREATE SET d:Addressable, d.primary_label = 'Decision', d.kind = 'dismiss', d.role = $role,
                d.at = datetime($at), d.command_id = $id, d.reason = $reason, d.reason_code = $reason_code
MERGE (d)-[:DECIDES]->(c)
WITH c, d, prior IS NULL AS applies
// The withdrawal in force, if the card's approval was undone: this decision supersedes it.
FOREACH (undone IN CASE WHEN applies THEN COLLECT {
    MATCH (c)<-[:DECIDES]-(u:Decision {kind: 'withdraw'}) WHERE NOT EXISTS { MATCH (:Decision)-[:SUPERSEDES]->(u) }
    RETURN u LIMIT 1 } ELSE [] END |
  MERGE (d)-[:SUPERSEDES]->(undone))
SET c.state = CASE WHEN applies THEN 'dismissed' ELSE c.state END,
    c.updated_at = CASE WHEN applies THEN d.at ELSE c.updated_at END
RETURN d.id AS decision, c.id AS card, c.state AS state
