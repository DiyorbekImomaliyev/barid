// ---
// id: agent_feedback_in_force
// title: The notes in force on a card, or on every card, as of a time
// description: >
//   Memory's read. A note (Feedback) applies to a card when it is ABOUT the card's unit, zone,
//   building or site and SILENCES the card's rule (a note that silences no rule silences every
//   rule of its target). It is in force at valid time at, as Barid knew it at record time
//   known_at, when valid_from <= at < valid_to (no valid_to: until further notice) and
//   recorded_at <= known_at < closed_at (not closed: still believed). known_at null means at: the
//   view as of that time. An earlier known_at is the audit view, in which a note retracted or
//   superseded since still shows. review_due says the note's review date has come by at, so its
//   card returns with "still true?". Each row names the ledger event the note comes FROM, so an
//   answer can quote the command it rests on. One row per card and note;
//   barid.agent.memory decides the card from its rows.
//   The read starts from the cards and seeks each place by id, so it touches only the notes about
//   those places. The two times are bound once, at the top: Python passes them as date-times,
//   the browser as text (Relate's WASM build takes JSON parameters only), and datetime() takes
//   either.
// params:
//   subject:
//     type: string?
//     description: Card id (C-<finding id>), or null for every card.
//   at:
//     type: string
//     description: Valid time, an instant with an offset (a date-time, or text YYYY-MM-DDThh:mm:ss+hh:mm).
//   known_at:
//     type: string?
//     description: Record time, an instant with an offset, as at; null means the same as at.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of rows to return (the agent's cap; Barid's own memory read asks for more).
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
//   silences: The rules it SILENCES, by id; empty means every rule of its target.
//   valid_from: From when it holds in the building.
//   valid_to: Until when it holds, or null.
//   recorded_at: When Barid recorded it.
//   review_at: The day it asks "still true?", or null.
//   review_due: Its review day has come by at.
//   supersedes: The same role's earlier note it replaced, or null.
//   source: The ledger event it comes FROM, which records the command that wrote it.
// ---
WITH datetime($at) AS at, datetime(coalesce($known_at, $at)) AS known
MATCH (c:InboxItem)
WHERE $subject IS NULL OR c.id = $subject
UNWIND [x IN [c.unit, c.zone, c.building, c.site] WHERE x IS NOT NULL] AS about
MATCH (place:Addressable {id: about})
MATCH (place)<-[:ABOUT]-(n:Feedback)
WHERE n.valid_from <= at AND (n.valid_to IS NULL OR at < n.valid_to)
  AND n.recorded_at <= known AND (n.closed_at IS NULL OR known < n.closed_at)
OPTIONAL MATCH (c)-[:RAISED_FOR]->(:Finding)-[:DETECTED_BY]->(r:Rule)
WITH c, r, at, about, n,
     EXISTS { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:DETECTED_BY]->(s:Rule) WHERE s.safety_floor = true } AS safety_floor
WITH c, r, safety_floor, at, about, n,
     COLLECT { MATCH (n)-[:SILENCES]->(s:Rule) RETURN s.id AS rule ORDER BY rule LIMIT 100 } AS silences
WHERE silences = [] OR r.id IN silences
RETURN c.id AS card,
       r.id AS rule,
       safety_floor,
       n.id AS feedback,
       n.kind AS kind,
       n.text AS text,
       n.by_role AS by_role,
       n.scope AS scope,
       about,
       silences,
       toString(n.valid_from) AS valid_from,
       toString(n.valid_to) AS valid_to,
       toString(n.recorded_at) AS recorded_at,
       toString(n.review_at) AS review_at,
       coalesce(n.review_at <= date(at), false) AS review_due,
       head(COLLECT { MATCH (n)-[:SUPERSEDES]->(o:Feedback) RETURN o.id ORDER BY o.id LIMIT 1 }) AS supersedes,
       head(COLLECT { MATCH (n)-[:FROM]->(e:LedgerEvent) RETURN e.id LIMIT 1 }) AS source
ORDER BY card, feedback
LIMIT $limit
