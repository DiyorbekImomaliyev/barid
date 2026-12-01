// ---
// id: card_memory
// title: Record memory's verdict on an open card
// description: >
//   Memory's one write to the inbox: barid.agent.memory decides from the notes in force, and this
//   records it on an open card (new or suppressed). The card is suppressed while a note suppresses
//   it and new otherwise; the flags name the notes behind the verdict. A card on a safety-floor
//   rule is never suppressed: given a suppressing note for one, the statement returns no row and
//   changes nothing, so a note can only lower its rank. A decided card (approved, dismissed,
//   withdrawn, verified) is not changed either. updated_at moves only when the state does, and
//   recording the same verdict again changes nothing.
// params:
//   card: STRING. The card id.
//   at: STRING. When memory decided, as an instant with an offset.
//   suppressed_by: STRING or null. The note that suppresses the card; null keeps it new.
//   rank_lowered_by: STRING or null. The note that lowers a safety-floor card's rank.
//   conflict: BOOLEAN. A confirm and another role's suppressing note are both in force.
//   review_due: BOOLEAN. A note in force on the card has reached its review day.
//   note_ids: LIST<STRING> or null. The notes in force on the card, oldest first.
// returns:
//   card: The card id.
//   state: Its state after.
// ---
MATCH (c:InboxItem {id: $card})-[:RAISED_FOR]->(f:Finding)
WHERE c.state IN ['new', 'suppressed']
  AND ($suppressed_by IS NULL OR NOT EXISTS { MATCH (f)-[:DETECTED_BY]->(r:Rule) WHERE r.safety_floor = true })
WITH c, CASE WHEN $suppressed_by IS NULL THEN 'new' ELSE 'suppressed' END AS verdict
WITH c, verdict, c.state <> verdict AS moved
SET c.updated_at = CASE WHEN moved THEN datetime($at) ELSE c.updated_at END,
    c.state = verdict,
    c.suppressed_by = $suppressed_by,
    c.rank_lowered_by = $rank_lowered_by,
    c.conflict = $conflict,
    c.review_due = $review_due,
    c.note_ids = $note_ids
RETURN c.id AS card, c.state AS state
