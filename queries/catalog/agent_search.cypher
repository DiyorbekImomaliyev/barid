// ---
// id: agent_search
// title: Search the graph by the words a person types - full-text and vector search, fused
// description: >
//   Hybrid search in one statement. Three ranked lists are read and fused by reciprocal rank,
//   as Relate's hybrid-recall recipe does: the full-text index over the search entries' words
//   (BM25, accents folded), the vector index over their embeddings (cosine, rescaled to [0, 1])
//   and the full-text index over the words of notes. An entry DESCRIBES one room, unit, finding,
//   rule or card (barid.agent.search). Each list keeps its best 50 of the kinds asked for, the
//   kind filtered inside the vector search and right after the full-text one, equal scores in id
//   order; a hit earns 1 / (60 + rank) from each list it is in, ranks from 1. A hit whose name or
//   tag is or starts with the words typed ranks first (the name or tag itself, then a name, then a
//   tag), the rest by their fused sum, equal sums by id. When neither words list finds anything
//   (the last word is still being typed), a fourth read, the words with the last as a prefix
//   ('board AND r*', the first 50 in id order), adds the entries whose name or tag begins with
//   them. A
//   search finds nothing, rather than the nearest spelling, when what was typed is not in the
//   graph: a typed word with a digit (a room number, a unit tag, a level) that no entry or note
//   holds, the last one as the start of a word; or no word found anywhere and no vector score of
//   at least 0.7 (a cosine of 0.4). Otherwise a vector score counts above 0.5, a positive cosine.
//   Each hit comes with where it is: the building and floor when it has one of each, up to three
//   units that serve or supply it, and the node a card's finding, a finding or a note is about.
// audience: harness
// params:
//   text:
//     type: string
//     description: The words to search for, lowercased and split into terms (barid.agent.search.terms); '' searches by the vector alone.
//   vector:
//     type: numbers
//     description: The hash-384 vector of the same words (barid.agent.search.embed); all zero finds nothing by vector.
//   kinds:
//     type: strings
//     values: [card, equipment, finding, note, room, rule]
//     description: The kinds of hit wanted.
//   limit:
//     type: int
//     range: [1, 50]
//     description: Most hits returned.
// returns:
//   kind: card, equipment, finding, note, room or rule.
//   id: The node's id.
//   label: Its primary label.
//   title: What to show for it.
//   rrf: Its fused score, the sum of 1 / (60 + rank) over the lists it is in.
//   words_rank: Its place in the full-text list (of entries, or of notes for a note), or null.
//   vector_rank: Its place in the vector list, or null.
//   words_score: Its full-text (BM25) score, or null.
//   vector_score: Its vector score in [0, 1], or null.
//   name_match: exact when its name or tag is the words typed, name when its name starts with them, tag when its tag does, or null.
//   building: The building it is in or serves, when exactly one.
//   floor: The floor it is on or serves, when exactly one.
//   served_by: Up to three ids of the units that serve it or supply it, in id order.
//   about: The node a card's finding, a finding or a note is about, or null.
// ---
WITH [t IN split(toLower($text), ' ') WHERE t <> ''] AS typed
WITH typed,
     reduce(s = '', t IN typed | s + CASE WHEN s = '' THEN '' ELSE ' ' END + t) AS phrase,
     reduce(q = '', t IN typed | q + CASE WHEN q = '' THEN '' ELSE ' AND ' END + t) + '*' AS begun,
     COLLECT {
       UNWIND range(0, size(typed) - 1) AS i
       WITH typed[i] + CASE WHEN i = size(typed) - 1 THEN '*' ELSE '' END AS word
       WHERE word =~ '.*[0-9].*'
       WITH word
       WHERE NOT EXISTS {
           MATCH (e:SearchEntry)
           SEARCH e IN (FULLTEXT INDEX search_entry_text FOR word LIMIT 1) SCORE AS score
         }
         AND NOT EXISTS {
           MATCH (n:Feedback)
           SEARCH n IN (FULLTEXT INDEX feedback_text FOR word LIMIT 1) SCORE AS score
         }
       RETURN word LIMIT 1
     } = [] AS held
WITH typed, phrase, held, begun,
     COLLECT {
       WITH $text AS words WHERE held AND words <> ''
       MATCH (e:SearchEntry)
       SEARCH e IN (FULLTEXT INDEX search_entry_text FOR words LIMIT 50) SCORE AS score
       WHERE e.kind IN $kinds
       MATCH (e)-[:DESCRIBES]->(x)
       RETURN {node: x, kind: e.kind, title: e.title, score: score} AS hit ORDER BY score DESC, x.id LIMIT 50
     } AS words,
     COLLECT {
       WITH $text AS words WHERE held AND words <> '' AND 'note' IN $kinds
       MATCH (n:Feedback)
       SEARCH n IN (FULLTEXT INDEX feedback_text FOR words LIMIT 50) SCORE AS score
       RETURN {node: n, kind: 'note', title: n.text, score: score} AS hit ORDER BY score DESC, n.id LIMIT 50
     } AS notes
WITH typed, phrase, held, words, notes,
     COLLECT {
       // When no word is found whole (the last is still being typed), the entries whose name or tag
       // begins with what is typed: the words typed, the last as a prefix.
       WITH begun WHERE held AND typed <> [] AND words = [] AND notes = []
       MATCH (e:SearchEntry)
       SEARCH e IN (FULLTEXT INDEX search_entry_text FOR begun LIMIT 50) SCORE AS score
       WHERE e.kind IN $kinds
         AND (toLower(left(e.title, size(typed[0]))) = typed[0]
              OR toLower(left(substring(e.id, 2), size(typed[0]))) = typed[0])
       MATCH (e)-[:DESCRIBES]->(x)
       RETURN {node: x, kind: e.kind, title: e.title} AS hit ORDER BY x.id LIMIT 50
     } AS begins
WITH typed, phrase, words, notes, begins,
     COLLECT {
       WITH typed <> [] AND words = [] AND notes = [] AND begins = [] AS unfound WHERE held
       MATCH (e:SearchEntry)
       SEARCH e IN (VECTOR INDEX search_entry_embedding FOR $vector WHERE e.kind IN $kinds LIMIT 50) SCORE AS score
       WITH e, score WHERE score > 0.5 AND (score >= 0.7 OR NOT unfound)
       MATCH (e)-[:DESCRIBES]->(x)
       RETURN {node: x, kind: e.kind, title: e.title, score: score} AS hit ORDER BY score DESC, x.id LIMIT 50
     } AS vector
UNWIND [i IN range(0, size(words) - 1) | words[i] + {words_rank: i + 1, words_score: words[i].score}]
     + [i IN range(0, size(notes) - 1) | notes[i] + {words_rank: i + 1, words_score: notes[i].score}]
     + [i IN range(0, size(vector) - 1) | vector[i] + {vector_rank: i + 1, vector_score: vector[i].score}]
     + begins AS hit
WITH typed, phrase, hit.node AS x, hit.kind AS kind, hit.title AS title,
     min(hit.words_rank) AS words_rank, max(hit.words_score) AS words_score,
     min(hit.vector_rank) AS vector_rank, max(hit.vector_score) AS vector_score
// A hit's name and tag as the words they are made of (as barid.agent.search.terms splits them),
// for the hits whose name or tag begins with the first word typed.
WITH phrase, x, kind, title, words_rank, words_score, vector_rank, vector_score,
     coalesce(1.0 / (60 + words_rank), 0.0) + coalesce(1.0 / (60 + vector_rank), 0.0) AS fused,
     CASE WHEN typed <> [] AND (toLower(left(title, size(typed[0]))) = typed[0]
                                OR toLower(left(x.id, size(typed[0]))) = typed[0])
       THEN [said IN [title, x.id] |
             reduce(s = '', w IN split(reduce(t = toLower(said), p IN [',', ':', ';', '(', ')', '%', "'", '"', '–', '-', '_', '.', '/', '&', '+', '#'] | replace(t, p, ' ')), ' ') |
                    CASE WHEN w = '' THEN s WHEN s = '' THEN w ELSE s + ' ' + w END)]
     END AS said
WITH x, kind, title, words_rank, words_score, vector_rank, vector_score, fused,
     CASE WHEN said IS NULL THEN 0
          WHEN phrase IN said THEN 3
          WHEN title <> x.id AND said[0] STARTS WITH phrase THEN 2
          WHEN said[1] STARTS WITH phrase THEN 1
          ELSE 0 END AS named
WHERE fused > 0 OR named > 0
ORDER BY named DESC, fused DESC, x.id
LIMIT $limit
WITH x, kind, title, words_rank, words_score, vector_rank, vector_score, named, fused,
     coalesce(COLLECT { MATCH (x)-[:RAISED_FOR]->(:Finding)-[:ON]->(a) RETURN a LIMIT 1 }[0],
              COLLECT { MATCH (x:Finding)-[:ON]->(a) RETURN a LIMIT 1 }[0],
              COLLECT { MATCH (x:Feedback)-[:ABOUT]->(a) RETURN a LIMIT 1 }[0], x) AS at
WITH x, at, kind, title, words_rank, words_score, vector_rank, vector_score, named, fused,
     COLLECT { MATCH (at:Zone) RETURN at LIMIT 1 }
     + COLLECT { MATCH (z:Zone)-[:HAS_ROOM]->(at) RETURN z LIMIT 10 }
     + COLLECT { MATCH (at)-[:FEEDS|HAS_PART]->{0,1}()-[:SERVES]->(z:Zone) RETURN DISTINCT z LIMIT 1000 } AS zones
WITH x, at, zones, kind, title, words_rank, words_score, vector_rank, vector_score, named, fused,
     COLLECT { UNWIND zones AS z MATCH (f:Floor)-[:HAS_ZONE]->(z) RETURN DISTINCT f LIMIT 1000 } AS floors
WITH x, at, zones, floors, kind, title, words_rank, words_score, vector_rank, vector_score, named, fused,
     COLLECT {
       UNWIND floors AS f
       MATCH (b:Building)-[:HAS_FLOOR]->(f)
       RETURN DISTINCT b.name AS name LIMIT 100
       UNION
       MATCH (at)-[:SERVES_BUILDING]->(b:Building)
       RETURN b.name AS name LIMIT 100
       UNION
       MATCH (at:Building)
       RETURN at.name AS name LIMIT 1
     } AS buildings,
     CASE WHEN at:Zone OR at:Room
       THEN COLLECT { UNWIND zones AS z MATCH (s)-[:SERVES]->(z) RETURN DISTINCT s.id AS id ORDER BY id LIMIT 3 }
       ELSE COLLECT {
         MATCH (s)-[:CHW_SUPPLIES|SUPPLIES_ETS|SERVES_BUILDING|FEEDS|HAS_PART]->(at)
         RETURN DISTINCT s.id AS id ORDER BY id LIMIT 3
       }
     END AS served_by
RETURN kind, x.id AS id, x.primary_label AS label, title,
       round(fused, 6) AS rrf, words_rank, vector_rank,
       round(words_score, 4) AS words_score, round(vector_score, 4) AS vector_score,
       CASE named WHEN 3 THEN 'exact' WHEN 2 THEN 'name' WHEN 1 THEN 'tag' END AS name_match,
       CASE WHEN size(buildings) = 1 THEN buildings[0] END AS building,
       CASE WHEN size(floors) = 1 THEN floors[0].name END AS floor,
       served_by,
       CASE WHEN at <> x THEN at.id END AS about
ORDER BY named DESC, fused DESC, id
LIMIT $limit
