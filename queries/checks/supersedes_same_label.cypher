// ---
// id: check_supersedes_same_label
// title: A correction replaces a fact of its own kind, and no chain of corrections loops
// description: >
//   SUPERSEDES corrects a fact without deleting it: a withdrawal supersedes the approval it
//   withdraws, a new note the note it replaces. An as-of query walks the chain back to the
//   fact in force, so a correction between two kinds of fact would mix them, and a chain that
//   returns to where it started has no fact in force at all. Chains are short (one per
//   correction); a loop is searched up to 100 corrections long. Returns violations; zero rows
//   means pass.
// returns:
//   fact: Id of the correcting fact, or of a fact on a loop.
//   corrects: Id of the fact it corrects, or null for a loop.
//   problem: What is wrong.
// ---
MATCH (a)-[:SUPERSEDES]->(b)
WHERE NOT coalesce(a.primary_label = b.primary_label, false)
RETURN a.id AS fact, b.id AS corrects,
       'a ' + coalesce(a.primary_label, 'node') + ' supersedes a ' + coalesce(b.primary_label, 'node') AS problem
LIMIT 100
UNION ALL
MATCH (a)
WHERE EXISTS { (a)-[:SUPERSEDES]->() } AND EXISTS { (a) (()-[:SUPERSEDES]->()){1,100} (a) }
RETURN a.id AS fact, null AS corrects, 'on a loop of corrections' AS problem
LIMIT 100
