// ---
// id: check_ledger_chain_shape
// title: The ledger is one chain, each event linked to the one before it
// description: >
//   Ledger events are numbered from 0 and each one after the first has exactly one PREV to
//   the event numbered one less, so the chain can be walked and its hashes checked in order
//   (barid audit verify checks the hashes; this check the shape they hang on). The first
//   event has no PREV, and no two events share a number. Returns violations; zero rows means
//   pass.
// returns:
//   event: Id of the event.
//   seq: Its number.
//   problem: What is wrong.
// ---
MATCH (e:LedgerEvent)
WITH e, COLLECT { MATCH (e)-[:PREV]->(p:LedgerEvent) RETURN p.seq LIMIT 3 } AS prev
WHERE (e.seq = 0 AND prev <> []) OR (e.seq <> 0 AND prev <> [e.seq - 1])
RETURN e.id AS event, e.seq AS seq,
       CASE WHEN e.seq = 0 THEN 'the first event has a PREV'
         ELSE 'PREV to ' + toString(prev) + ', not to ' + toString(e.seq - 1) END AS problem
LIMIT 100
UNION ALL
MATCH (e:LedgerEvent)
WITH e.seq AS seq, collect(e.id) AS events
WHERE size(events) > 1
UNWIND events AS event
RETURN event, seq, 'its number is shared' AS problem
LIMIT 100
