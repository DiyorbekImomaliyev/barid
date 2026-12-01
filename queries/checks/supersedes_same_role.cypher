// ---
// id: check_supersedes_same_role
// title: A note is superseded only by a note of the same role
// description: >
//   One role's note never silently overrides another's: when two roles disagree, both notes
//   stay in force and the card shows the conflict. So a Feedback that SUPERSEDES another must
//   be written by the same role (by_role). Returns violations; zero rows means pass.
// returns:
//   feedback: Id of the superseding note.
//   by_role: Its role.
//   supersedes: Id of the note it supersedes.
//   superseded_role: That note's role.
// ---
MATCH (a:Feedback)-[:SUPERSEDES]->(b:Feedback)
WHERE NOT coalesce(a.by_role = b.by_role, false)
RETURN a.id AS feedback, a.by_role AS by_role, b.id AS supersedes, b.by_role AS superseded_role
LIMIT 100
