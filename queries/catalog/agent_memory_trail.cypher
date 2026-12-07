// ---
// id: agent_memory_trail
// title: Why a card is quiet, as a trail from the card to the commands behind it
// description: >
//   The notes behind a card's memory verdict (the notes in force on it when memory last read it,
//   oldest first), each with its trail of evidence: what the note does to the card (suppresses
//   it, lowers its rank, or is in force beside them), what it says and which role said it, the
//   place it is ABOUT and the rules it SILENCES, the hash-chained ledger event it comes FROM (the
//   command that wrote it), and the same role's earlier notes it SUPERSEDES, walked down the
//   chain newest first, each with the event it came from. path lists the same trail as hops a
//   screen can draw: each hop names the node it is reached from and the relationship between
//   them. A card no note touched returns no row; agent_feedback_in_force asks the same of any
//   time, as known at any time.
// params:
//   card:
//     type: string
//     description: Card id (C-<finding id>).
//   limit:
//     type: int
//     range: [1, 50]
//     description: Maximum number of notes to return.
// returns:
//   card: The card id.
//   state: The card's state (suppressed when a note keeps it quiet).
//   note: The note {id, kind, text, by_role, scope, recorded_at, valid_to, review_at}.
//   effect: suppresses, lowers_rank (a safety-floor card is ranked lower, never hidden) or in_force.
//   about: The place it is ABOUT {id, label, name}.
//   silences: The rules it SILENCES, by id; empty means every rule of that place.
//   source: The ledger event it comes FROM {id, seq, kind, at, hash}, or null.
//   superseded: The notes it replaced, newest first, at most 20 [{id, kind, text, by_role,
//     recorded_at, closed_at, superseded_by, source}].
//   path: The trail as hops [{kind, id, rel, from}], in order the card, the note (rel is its
//     effect), its place, its rules, its event, then each superseded note and its event.
// ---
MATCH (c:InboxItem {id: $card})
UNWIND range(0, size(coalesce(c.note_ids, [])) - 1) AS i
MATCH (n:Feedback {id: c.note_ids[i]})-[:ABOUT]->(place)
OPTIONAL MATCH (n)-[:FROM]->(e:LedgerEvent)
WITH c, i, n, place, e,
     CASE n.id WHEN c.suppressed_by THEN 'suppresses' WHEN c.rank_lowered_by THEN 'lowers_rank' ELSE 'in_force' END
       AS effect,
     COLLECT { MATCH (n)-[:SILENCES]->(r:Rule) RETURN r.id AS rule ORDER BY rule LIMIT 100 } AS silences,
     COLLECT {
       MATCH (n)-[:SUPERSEDES]->{1,20}(old:Feedback)
       RETURN old {.id, .kind, .text, .by_role, recorded_at: toString(old.recorded_at),
                   closed_at: toString(old.closed_at),
                   superseded_by: head(COLLECT { MATCH (newer:Feedback)-[:SUPERSEDES]->(old) RETURN newer.id LIMIT 1 }),
                   source: head(COLLECT { MATCH (old)-[:FROM]->(x:LedgerEvent) RETURN x.id LIMIT 1 })} AS earlier
       ORDER BY earlier.recorded_at DESC, earlier.id LIMIT 20
     } AS superseded
RETURN c.id AS card,
       c.state AS state,
       n {.id, .kind, .text, .by_role, .scope, recorded_at: toString(n.recorded_at),
          valid_to: toString(n.valid_to), review_at: toString(n.review_at)} AS note,
       effect,
       {id: place.id, label: place.primary_label, name: place.name} AS about,
       silences,
       CASE WHEN e IS NULL THEN null ELSE e {.id, .seq, .kind, .hash, at: toString(e.at)} END AS source,
       superseded,
       [{kind: 'InboxItem', id: c.id, rel: null, from: null},
        {kind: 'Feedback', id: n.id, rel: effect, from: c.id},
        {kind: place.primary_label, id: place.id, rel: 'ABOUT', from: n.id}]
       + [rule IN silences | {kind: 'Rule', id: rule, rel: 'SILENCES', from: n.id}]
       + CASE WHEN e IS NULL THEN [] ELSE [{kind: 'LedgerEvent', id: e.id, rel: 'FROM', from: n.id}] END
       + reduce(hops = [], o IN superseded |
           hops + [{kind: 'Feedback', id: o.id, rel: 'SUPERSEDES', from: o.superseded_by}]
                + CASE WHEN o.source IS NULL THEN []
                    ELSE [{kind: 'LedgerEvent', id: o.source, rel: 'FROM', from: o.id}] END) AS path
ORDER BY i
LIMIT $limit
