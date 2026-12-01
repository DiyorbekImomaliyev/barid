// ---
// id: web_audit_events
// title: The ledger newest first, each event with the card it is about
// description: >
//   The hash chain's events, newest first, up to the limit: sequence, id, kind, time, subject,
//   the role and reason of a decision, the event's hash and previous hash and its payload (the
//   canonical JSON text, as hashed). When the event records a decision or a card, the card's
//   id, title and building come with it, and for a withdrawal the approval it undoes. Events
//   about notes or judgments carry no card. The Audit screen words each row from these and
//   recomputes the chain in the browser from the payloads and hashes.
// params:
//   limit: Maximum number of events.
// returns:
//   seq: Position in the chain, from 0.
//   id: Event id.
//   kind: Event kind.
//   at: When, as the store writes an instant.
//   subject: Id of what the event records.
//   role: The role that decided, or null.
//   reason: The decision's reason, or null.
//   hash: The event's hash.
//   prev_hash: The hash of the event before it.
//   payload: The canonical JSON text of the payload.
//   card: The card (id, title, building name), or null.
//   undoes: The id of the decision a withdrawal supersedes, or null.
//   published: The head hash the store was published with (the bundle's ledger_head), or null.
// ---
OPTIONAL MATCH (bn:Bundle)
WITH bn.ledger_head AS published
ORDER BY bn.id
LIMIT 1
MATCH (e:LedgerEvent)
WITH e, published
ORDER BY e.seq DESC
LIMIT $limit
OPTIONAL MATCH (e)-[:RECORDS]->(d:Decision)
OPTIONAL MATCH (d)-[:DECIDES]->(dc:InboxItem)
OPTIONAL MATCH (e)-[:RECORDS]->(ci:InboxItem)
OPTIONAL MATCH (d)-[:SUPERSEDES]->(a:Decision)
WITH e, d, a, published, coalesce(dc, ci) AS c
OPTIONAL MATCH (b:Building {id: c.building})
RETURN e.seq AS seq,
       e.id AS id,
       e.kind AS kind,
       toString(e.at) AS at,
       e.subject AS subject,
       d.role AS role,
       d.reason AS reason,
       e.hash AS hash,
       e.prev_hash AS prev_hash,
       e.payload_json AS payload,
       CASE WHEN c IS NULL THEN null ELSE {id: c.id, title: c.title, building: b.name} END AS card,
       a.id AS undoes,
       published
ORDER BY seq DESC
LIMIT $limit
