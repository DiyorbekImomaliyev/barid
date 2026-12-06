// ---
// id: command_feedback
// title: Record a note about a card's entity, in force for a period
// description: >
//   A person writes a note (Feedback F-<command id>): note, expect (the use was expected, stored
//   as kind expected) or confirm (a real fault). It is ABOUT the card's entity at the command's
//   scope: the site, the building, the zone or the unit the card names; a scope the card has no
//   entity for returns no row. It is in force from the command's time until valid_to, or until
//   its review date. It SILENCES the rules it names, each of which must be in the graph (a rule
//   id it cannot find returns no row, so a typo never widens a note to every rule); a note that
//   names none silences every rule of its target. Whether a note suppresses a card is decided by
//   memory, not here. A note supersedes the same role's earlier notes on the same subject (the
//   same entity, scope and silenced rules) that are still in force when it starts: each is
//   closed at the note's time with closed_reason superseded and closed_by this command, linked
//   by SUPERSEDES and kept. Another role's note is never superseded, so a disagreement stays
//   visible. The note's provenance, FROM the ledger event that records this command, and
//   CLOSED_BY on the notes it closes, are linked by ledger_append when that event is written.
//   Applying the same command again changes nothing and returns the same row. No row means
//   refused. Times arrive as text (a command is JSON, and Relate's WASM build takes JSON
//   parameters only) and are converted where they are stored; nothing here seeks by time.
// commands: [note, expect, confirm]
// params:
//   id: STRING. The command id.
//   kind: STRING. note, expect or confirm.
//   target: STRING. The card id.
//   role: STRING. The role that writes the note.
//   at: STRING. When, as an instant with an offset; the note is in force from then.
//   reason: STRING. The note's text.
//   scope: STRING. site, building, zone or unit.
//   review_at: STRING or null. The date (YYYY-MM-DD) the note asks "still true?".
//   valid_to: STRING or null. When the note stops being in force, as an instant with an offset.
//   rule_ids: LIST<STRING> or null. The rules it silences, by id.
// returns:
//   feedback: The note's id.
//   card: The card id.
//   about: The entity the note is about.
// ---
MATCH (c:InboxItem {id: $target})
WITH c, CASE $scope
          WHEN 'site' THEN c.site
          WHEN 'building' THEN c.building
          WHEN 'zone' THEN c.zone
          WHEN 'unit' THEN c.unit
        END AS about
MATCH (x:Addressable {id: about})
WHERE $kind IN ['note', 'expect', 'confirm'] AND ($review_at IS NOT NULL OR $valid_to IS NOT NULL)
  AND all(rule IN coalesce($rule_ids, []) WHERE EXISTS { MATCH (:Rule {id: rule}) })
OPTIONAL MATCH (prior:Feedback {id: 'F-' + $id})
WITH c, x, prior
WHERE prior IS NULL OR EXISTS { MATCH (prior)-[:ABOUT]->(x) }
MERGE (fb:Feedback {id: 'F-' + $id})
  ON CREATE SET fb:Addressable, fb.primary_label = 'Feedback',
                fb.kind = CASE $kind WHEN 'expect' THEN 'expected' ELSE $kind END, fb.text = $reason,
                fb.valid_from = datetime($at), fb.recorded_at = datetime($at),
                fb.by_role = $role, fb.scope = $scope,
                fb.valid_to = datetime($valid_to), fb.review_at = date($review_at)
MERGE (fb)-[:ABOUT]->(x)
WITH c, x, fb
FOREACH (r IN COLLECT { MATCH (r:Rule) WHERE r.id IN coalesce($rule_ids, []) RETURN r LIMIT 100 } |
  MERGE (fb)-[:SILENCES]->(r))
WITH c, x, fb, COLLECT { MATCH (fb)-[:SILENCES]->(r:Rule) RETURN r.id AS rule ORDER BY rule LIMIT 100 } AS silences
OPTIONAL MATCH (x)<-[:ABOUT]-(old:Feedback)
WHERE old.id <> fb.id AND old.by_role = fb.by_role AND old.scope = fb.scope
  AND old.recorded_at <= fb.recorded_at AND (old.valid_to IS NULL OR old.valid_to > fb.valid_from)
  AND (old.closed_at IS NULL OR EXISTS { MATCH (fb)-[:SUPERSEDES]->(old) })
  AND COLLECT { MATCH (old)-[:SILENCES]->(r:Rule) RETURN r.id AS rule ORDER BY rule LIMIT 100 } = silences
FOREACH (_ IN CASE WHEN old IS NULL THEN [] ELSE [1] END |
  SET old.closed_at = coalesce(old.closed_at, fb.recorded_at),
      old.closed_reason = coalesce(old.closed_reason, 'superseded'),
      old.closed_by = coalesce(old.closed_by, $id)
  MERGE (fb)-[:SUPERSEDES]->(old))
WITH DISTINCT c, x, fb
RETURN fb.id AS feedback, c.id AS card, x.id AS about
