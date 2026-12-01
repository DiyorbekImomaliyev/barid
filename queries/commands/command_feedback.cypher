// ---
// id: command_feedback
// title: Record a note about a card's entity, in force for a period
// description: >
//   A person writes a note (Feedback F-<command id>): note, expect (the use was expected, stored
//   as kind expected) or confirm (a real fault). It is ABOUT the card's entity at the command's
//   scope: the site, the building, the zone or the unit the card names; a scope the card has no
//   entity for returns no row. It is in force from the command's time until valid_to, or until
//   its review date. It SILENCES the rules it names (none named: every rule of its target).
//   Whether a note suppresses a card is decided by memory, not here. Applying the same command
//   again changes nothing and returns the same row. No row means refused.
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
//   rule_ids: LIST<STRING> or null. The rules it silences.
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
OPTIONAL MATCH (prior:Feedback {id: 'F-' + $id})
WITH c, x, prior
WHERE prior IS NULL OR EXISTS { MATCH (prior)-[:ABOUT]->(x) }
MERGE (fb:Feedback {id: 'F-' + $id})
  ON CREATE SET fb:Addressable, fb.primary_label = 'Feedback',
                fb.kind = CASE $kind WHEN 'expect' THEN 'expected' ELSE $kind END, fb.text = $reason, fb.valid_from = datetime($at), fb.recorded_at = datetime($at),
                fb.by_role = $role, fb.scope = $scope, fb.source_command = $id,
                fb.valid_to = datetime($valid_to), fb.review_at = date($review_at), fb.rule_ids = $rule_ids
MERGE (fb)-[:ABOUT]->(x)
WITH c, x, fb
OPTIONAL MATCH (r:Rule)
WHERE r.id IN coalesce($rule_ids, [])
FOREACH (_ IN CASE WHEN r IS NULL THEN [] ELSE [1] END | MERGE (fb)-[:SILENCES]->(r))
WITH DISTINCT c, x, fb
RETURN fb.id AS feedback, c.id AS card, x.id AS about
