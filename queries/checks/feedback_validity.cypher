// ---
// id: check_feedback_validity
// title: A note's valid time and its closing agree
// description: >
//   A Feedback note is in force from valid_from until valid_to (open when null) and, as a
//   record, until closed_at. A note is closed for one of two reasons: 'superseded', when a
//   newer note of the same role replaces it (it then has a superseding note, and a note
//   with one is closed), or 'retracted', when its author withdraws it (it has no successor by
//   design). An as-of query trusts these fields, so a valid time that ends before it starts,
//   or a closing without its reason, its reason without its closing, or its successor, would
//   make it count a note wrongly. Returns violations; zero rows means pass.
// returns:
//   feedback: Id of the note.
//   problem: What is wrong.
// ---
MATCH (f:Feedback)
WHERE f.valid_to IS NOT NULL AND f.valid_to <= f.valid_from
RETURN f.id AS feedback, 'valid_to is not after valid_from' AS problem
LIMIT 100
UNION ALL
MATCH (f:Feedback)
WHERE (f.closed_at IS NULL) <> (f.closed_reason IS NULL)
   OR (f.closed_reason IS NOT NULL AND NOT f.closed_reason IN ['superseded', 'retracted'])
RETURN f.id AS feedback,
       CASE WHEN f.closed_reason IS NULL THEN 'closed without a reason'
         WHEN f.closed_at IS NULL THEN 'a closing reason but no closed_at'
         ELSE 'closed_reason ' + f.closed_reason + ' is not superseded or retracted' END AS problem
LIMIT 100
UNION ALL
MATCH (f:Feedback)
WITH f, EXISTS { (:Feedback)-[:SUPERSEDES]->(f) } AS replaced
WHERE (f.closed_reason = 'superseded') <> replaced
RETURN f.id AS feedback,
       CASE WHEN replaced THEN 'superseded but not closed as superseded'
         ELSE 'closed as superseded but nothing supersedes it' END AS problem
LIMIT 100
