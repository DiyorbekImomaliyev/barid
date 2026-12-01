// ---
// id: command_retract
// title: Retract a note
// description: >
//   A person retracts a note in force: it is closed at the command's time with closed_reason
//   retracted and closed_by the command id, and stays in the graph, so an as-of query before
//   that time still sees it. A card the note suppressed opens again, and a card whose rank it
//   lowered ranks as before. A note already closed by another command returns no row (refused).
//   Applying the same command again changes nothing and returns the same row.
// commands: [retract]
// params:
//   id: STRING. The command id.
//   target: STRING. The note id (F-<command id>).
//   role: STRING. The role that retracts.
//   at: STRING. When, as an instant with an offset.
//   reason: STRING. Why; kept in the ledger event with the command.
// returns:
//   feedback: The note's id.
//   reopened: Cards that opened again.
// ---
MATCH (fb:Feedback {id: $target})
WHERE fb.closed_at IS NULL OR fb.closed_by = $id
SET fb.closed_at = coalesce(fb.closed_at, datetime($at)),
    fb.closed_reason = coalesce(fb.closed_reason, 'retracted'),
    fb.closed_by = coalesce(fb.closed_by, $id)
WITH fb
OPTIONAL MATCH (c:InboxItem)
WHERE c.suppressed_by = fb.id OR c.rank_lowered_by = fb.id
WITH fb, c, c.suppressed_by = fb.id AS hidden
FOREACH (_ IN CASE WHEN hidden THEN [1] ELSE [] END |
  SET c.state = 'new', c.suppressed_by = null, c.updated_at = fb.closed_at)
FOREACH (_ IN CASE WHEN c.rank_lowered_by = fb.id THEN [1] ELSE [] END | SET c.rank_lowered_by = null)
RETURN fb.id AS feedback, collect(CASE WHEN hidden THEN c.id END) AS reopened
