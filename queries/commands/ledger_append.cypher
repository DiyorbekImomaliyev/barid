// ---
// id: ledger_append
// title: Append one event to a site's hash chain
// description: >
//   Writes LedgerEvent E-<site>-<seq> with the hash its writer computed (see the ledger event
//   contract for the rule) and links it PREV to event seq - 1 and RECORDS to its subject. It
//   appends only at the head: event 0 needs the all-zero prev_hash, any other event needs event
//   seq - 1 with hash = prev_hash. Replaying an event already in the chain with the same hash
//   returns the same row; anything else returns no row (refused), so a fork cannot be written.
//   The hash itself is checked in code, which recomputes the chain.
//   The event is where memory's provenance points, as an agent-memory fact points at the episode
//   it was learned in: the note a feedback_added event records comes FROM it, and the notes that
//   note supersedes are CLOSED_BY it; the note a feedback_retracted event records is CLOSED_BY
//   it. The links go here because the event is written after its command's statement, in the
//   same transaction in Python and as the next statement in the browser.
// params:
//   id: STRING. E-<site>-<seq>.
//   seq: INTEGER. Position in the chain, from 0.
//   kind: STRING. The event kind.
//   subject: STRING. Id of what the event records.
//   at: STRING. The event time, as an instant with an offset.
//   payload_json: STRING. Canonical JSON of the payload.
//   prev_hash: STRING. Hash of event seq - 1.
//   hash: STRING. This event's hash.
// returns:
//   event: The event id.
//   hash: Its hash.
// ---
WITH left($id, size($id) - size(toString($seq))) AS stem
WHERE $id = stem + toString($seq)
OPTIONAL MATCH (existing:LedgerEvent {id: $id})
OPTIONAL MATCH (prev:LedgerEvent {id: stem + toString($seq - 1)})
WITH existing, prev
WHERE (existing IS NOT NULL AND existing.hash = $hash)
   OR (existing IS NULL AND $seq = 0
       AND $prev_hash = 'sha256:0000000000000000000000000000000000000000000000000000000000000000')
   OR (existing IS NULL AND prev.hash = $prev_hash)
MERGE (e:LedgerEvent {id: $id})
  ON CREATE SET e:Addressable, e.primary_label = 'LedgerEvent', e.seq = $seq, e.kind = $kind,
                e.subject = $subject, e.at = datetime($at), e.payload_json = $payload_json,
                e.prev_hash = $prev_hash, e.hash = $hash
FOREACH (_ IN CASE WHEN prev IS NULL THEN [] ELSE [1] END | MERGE (e)-[:PREV]->(prev))
WITH e
OPTIONAL MATCH (subject:Addressable {id: $subject})
FOREACH (_ IN CASE WHEN subject IS NULL THEN [] ELSE [1] END | MERGE (e)-[:RECORDS]->(subject))
WITH e, subject, CASE WHEN subject:Feedback THEN $kind END AS note_event
FOREACH (_ IN CASE WHEN note_event = 'feedback_added' THEN [1] ELSE [] END | MERGE (subject)-[:FROM]->(e))
FOREACH (_ IN CASE WHEN note_event = 'feedback_retracted' THEN [1] ELSE [] END | MERGE (subject)-[:CLOSED_BY]->(e))
FOREACH (old IN CASE WHEN note_event = 'feedback_added'
                  THEN COLLECT { MATCH (subject)-[:SUPERSEDES]->(old:Feedback) RETURN old LIMIT 1000 }
                  ELSE [] END |
  MERGE (old)-[:CLOSED_BY]->(e))
RETURN e.id AS event, e.hash AS hash
