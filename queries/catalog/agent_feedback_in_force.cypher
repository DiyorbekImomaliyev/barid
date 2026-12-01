// ---
// id: agent_feedback_in_force
// title: The notes in force on a card, or on every card, as of a time
// description: >
//   Memory's read. A note (Feedback) applies to a card when it is ABOUT the card's unit, zone,
//   building or site and silences the card's rule (a note naming no rules silences every rule of
//   its target). It is in force at valid time at, as Barid knew it at record time known_at, when
//   valid_from <= at < valid_to (no valid_to: until further notice) and recorded_at <= known_at <
//   closed_at (not closed: still believed). known_at null means at: the view as of that time. An
//   earlier known_at is the audit view, in which a note retracted or superseded since still
//   shows. review_due says the note's review date has come by at, so its card returns with
//   "still true?". One row per card and note; barid.agent.memory decides the card from its rows.
// params:
//   subject: Card id (C-<finding id>), or null for every card.
//   at: Valid time, an instant with an offset (YYYY-MM-DDThh:mm:ss+hh:mm).
//   known_at: Record time, an instant with an offset; null means the same as at.
//   limit: Maximum number of rows to return.
// returns:
//   card: The card the note applies to.
//   rule: The card's rule, or null.
//   safety_floor: The card holds a finding of a safety-floor rule, so a note may lower the card, never hide it.
//   feedback: The note's id.
//   kind: expected, false_alarm, confirm or note.
//   text: What the person said.
//   by_role: The role that said it.
//   scope: site, building, zone or unit.
//   about: The entity it is about.
//   rule_ids: The rules it silences; empty means every rule of its target.
//   valid_from: From when it holds in the building.
//   valid_to: Until when it holds, or null.
//   recorded_at: When Barid recorded it.
//   review_at: The day it asks "still true?", or null.
//   review_due: Its review day has come by at.
//   supersedes: The same role's earlier note it replaced, or null.
//   source_command: The command that wrote it.
// ---
MATCH (c:InboxItem)
WHERE $subject IS NULL OR c.id = $subject
OPTIONAL MATCH (c)-[:RAISED_FOR]->(:Finding)-[:DETECTED_BY]->(r:Rule)
WITH c, r, datetime($at) AS at, datetime(coalesce($known_at, $at)) AS known
UNWIND [x IN [c.unit, c.zone, c.building, c.site] WHERE x IS NOT NULL] AS about
MATCH (:Addressable {id: about})<-[:ABOUT]-(n:Feedback)
WHERE n.valid_from <= at AND (n.valid_to IS NULL OR at < n.valid_to)
  AND n.recorded_at <= known AND (n.closed_at IS NULL OR known < n.closed_at)
  AND (n.rule_ids IS NULL OR r.id IN n.rule_ids)
RETURN c.id AS card,
       r.id AS rule,
       EXISTS { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:DETECTED_BY]->(s:Rule) WHERE s.safety_floor = true } AS safety_floor,
       n.id AS feedback,
       n.kind AS kind,
       n.text AS text,
       n.by_role AS by_role,
       n.scope AS scope,
       about,
       coalesce(n.rule_ids, []) AS rule_ids,
       toString(n.valid_from) AS valid_from,
       toString(n.valid_to) AS valid_to,
       toString(n.recorded_at) AS recorded_at,
       toString(n.review_at) AS review_at,
       coalesce(n.review_at <= date(at), false) AS review_due,
       head(COLLECT { MATCH (n)-[:SUPERSEDES]->(o:Feedback) RETURN o.id ORDER BY o.id LIMIT 1 }) AS supersedes,
       n.source_command AS source_command
ORDER BY card, feedback
LIMIT $limit
