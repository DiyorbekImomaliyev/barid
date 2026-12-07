// ---
// id: fdd_fault_search
// title: Search fault notes in words, then place each hit in the topology
// description: >
//   Full-text search over every fault's code and note (the fault_text index: Lucene syntax,
//   so "valve leak", "overcool*", "note:ramadan AND note:AHU" and fuzzy terms such as
//   "dampr~1" all work), best match first. Each hit is then placed in the building: the
//   equipment it is on, the units upstream of that equipment, the buildings and zones showing
//   its symptoms, and how many other open faults sit on the same equipment. The optional
//   building and status filters sit right after SCORE AS, where Relate 1.4 applies them to
//   the matches before the search's LIMIT: `limit` matches that pass them come back, the best
//   first, not the filtered few of the best `limit` overall.
// params:
//   text:
//     type: string
//     description: Full-text query in Lucene syntax.
//   building:
//     type: string?
//     description: Building id, or null for every building.
//   status:
//     type: string?
//     values: [open, resolved]
//     description: open, resolved, or null for both.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Most matches returned, after the filters.
// returns:
//   fault: Fault id.
//   score: Full-text relevance (higher is better).
//   code: Rule code.
//   title: What the rule checks.
//   status: open or resolved.
//   severity: Severity 0 to 1.
//   equipment: Id of the equipment or zone the fault is on.
//   equipment_label: Its primary label.
//   upstream: Ids of units upstream of it (at most four hops), the farthest first, at most 100.
//   buildings: Buildings whose zones show the symptoms, at most 100.
//   zones: Zones showing symptoms, at most 1000 (a site's zones).
//   open_on_same_equipment: Other open faults on the same equipment.
//   first_seen: First sample of the first episode.
//   last_seen: Last sample of the latest episode.
//   excerpt: The first 280 characters of the note.
// ---
MATCH (f:Fault)
SEARCH f IN (FULLTEXT INDEX fault_text FOR $text LIMIT $limit) SCORE AS score
WHERE ($status IS NULL OR f.status = $status)
  AND ($building IS NULL OR EXISTS {
    MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building {id: $building})
  })
MATCH (f)-[:ON]->(eq)
WITH f, eq, score, COLLECT {
  MATCH (f)-[:SYMPTOM_IN]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(b:Building)
  RETURN DISTINCT b.id ORDER BY b.id LIMIT 100
} AS buildings
RETURN f.id AS fault,
       score,
       f.code AS code,
       f.title AS title,
       f.status AS status,
       f.severity AS severity,
       eq.id AS equipment,
       eq.primary_label AS equipment_label,
       COLLECT {
         MATCH p = (eq) (()<-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES]-()){1,4} (up)
         WITH up, max(length(p)) AS hops
         RETURN up.id ORDER BY hops DESC, up.id LIMIT 100
       } AS upstream,
       buildings,
       COLLECT { MATCH (f)-[:SYMPTOM_IN]->(z:Zone) RETURN z.id ORDER BY z.id LIMIT 1000 } AS zones,
       COUNT { MATCH (other:Fault {status: 'open'})-[:ON]->(eq) WHERE other <> f } AS open_on_same_equipment,
       f.first_seen AS first_seen,
       f.last_seen AS last_seen,
       left(f.note, 280) AS excerpt
ORDER BY score DESC, fault
LIMIT $limit
