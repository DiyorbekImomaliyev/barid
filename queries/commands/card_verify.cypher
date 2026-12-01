// ---
// id: card_verify
// title: Mark an approved card verified once M&V verified its work order
// description: >
//   The only way a card becomes verified: the approval in force on it AUTHORISES a work order
//   that is VERIFIED_BY an Outcome whose verdict is verified. Any other verdict, or no outcome,
//   returns no row and leaves the card approved. Applying it again returns the same row.
// params:
//   card: STRING. The card id.
//   at: STRING. When the verdict was recorded, as an instant with an offset.
// returns:
//   card: The card id.
//   state: verified.
//   outcome: The outcome that verified it.
// ---
MATCH (c:InboxItem {id: $card})<-[:DECIDES]-(a:Decision {kind: 'approve'})
      -[:AUTHORISES]->(:Intervention)-[:VERIFIED_BY]->(o:Outcome {verdict: 'verified'})
WHERE c.state IN ['approved', 'verified'] AND NOT EXISTS { MATCH (:Decision)-[:SUPERSEDES]->(a) }
WITH c, min(o.id) AS outcome
SET c.updated_at = CASE WHEN c.state = 'approved' THEN datetime($at) ELSE c.updated_at END,
    c.state = 'verified'
RETURN c.id AS card, c.state AS state, outcome
