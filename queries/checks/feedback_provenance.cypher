// ---
// id: check_feedback_provenance
// title: Every note comes FROM one ledger event, and a closed note is CLOSED_BY the one that closed it
// description: >
//   Memory's provenance is in its links, so an audit walks from a note to the command that wrote
//   it and to the command that closed it, and the hash chain vouches for both. Every Feedback
//   has exactly one FROM, to the feedback_added event that RECORDS it, timed at its recorded_at.
//   A closed note has exactly one CLOSED_BY and an open note none. A retracted note's is the
//   feedback_retracted event that RECORDS it; a superseded note's is the event the note that
//   SUPERSEDES it comes FROM. Either way the event is timed at closed_at and holds the command
//   closed_by names (an event's payload is the command's canonical JSON, so its id appears there
//   as "id":"<command id>"). The links and the fields hold the same facts twice; this check is
//   what keeps them in step. Returns violations; zero rows means pass.
// returns:
//   feedback: Id of the note.
//   problem: What is wrong.
// ---
MATCH (n:Feedback)
WITH n, COLLECT { MATCH (n)-[:FROM]->(e:LedgerEvent) RETURN e LIMIT 3 } AS sources
WITH n, sources, sources[0] AS e
WHERE size(sources) <> 1
   OR NOT (e.kind = 'feedback_added' AND e.at = n.recorded_at AND EXISTS { MATCH (e)-[:RECORDS]->(n) })
RETURN n.id AS feedback,
       CASE size(sources)
         WHEN 0 THEN 'no FROM: the event that wrote it is not linked'
         WHEN 1 THEN 'it comes FROM ' + e.id + ', which is not the feedback_added event recording it at its recorded_at'
         ELSE 'more than one FROM' END AS problem
LIMIT 100
UNION ALL
MATCH (n:Feedback)
WITH n, COLLECT { MATCH (n)-[:CLOSED_BY]->(e:LedgerEvent) RETURN e LIMIT 3 } AS closers
WITH n, closers, closers[0] AS e
WHERE size(closers) <> CASE WHEN n.closed_at IS NULL THEN 0 ELSE 1 END
   OR (e IS NOT NULL AND NOT (
         e.at = n.closed_at
         AND e.payload_json CONTAINS '"id":"' + n.closed_by + '"'
         AND CASE n.closed_reason
               WHEN 'retracted' THEN e.kind = 'feedback_retracted' AND EXISTS { MATCH (e)-[:RECORDS]->(n) }
               WHEN 'superseded' THEN e.kind = 'feedback_added'
                 AND EXISTS { MATCH (e)<-[:FROM]-(:Feedback)-[:SUPERSEDES]->(n) }
               ELSE false
             END))
RETURN n.id AS feedback,
       CASE
         WHEN n.closed_at IS NULL AND size(closers) > 0 THEN 'open, yet CLOSED_BY ' + e.id
         WHEN size(closers) = 0 THEN 'closed (' + coalesce(n.closed_reason, 'no reason') + ') with no CLOSED_BY'
         WHEN size(closers) > 1 THEN 'more than one CLOSED_BY'
         ELSE 'CLOSED_BY ' + e.id + ', which is not the event that ' + coalesce(n.closed_reason, 'closed') + ' it'
       END AS problem
LIMIT 100
