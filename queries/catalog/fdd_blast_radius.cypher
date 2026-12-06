// ---
// id: fdd_blast_radius
// title: Upstream equipment ranked by how many symptomatic zones it explains
// description: >
//   Root-cause triage across the topology. It starts from every zone that has an open fault
//   of its own (a zone rule such as zone_too_cold or zone_overcooled_unscheduled), optionally
//   only from some rules and in one building, and walks upstream along the air and
//   chilled-water distribution (VAV box or fan-coil unit, AHU, energy transfer station,
//   cooling plant; at most four hops). Every unit reached is ranked by how many of the
//   symptomatic zones it serves, then by the share of all the zones it serves that are
//   symptomatic: one AHU behind five cold zones is a better suspect than five separate
//   zone faults. Each candidate's own open faults are listed, since a unit that is both
//   upstream of the symptoms and faulty itself is the likeliest cause.
// params:
//   building:
//     type: string?
//     description: Building id, or null for every building.
//   rules:
//     type: strings?
//     description: List of zone rule ids whose faults count as symptoms, or null for any rule.
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of candidates to return.
// returns:
//   candidate: Id of the upstream unit.
//   label: Its primary label (VAV, FCU, MAU, AHU, ETS or CoolingPlant).
//   symptomatic_zones: How many symptomatic zones it serves.
//   served_zones: How many zones it serves in all, counted up to 1000 (a site's zones).
//   share_symptomatic: symptomatic_zones / served_zones.
//   zones: The symptomatic zones it serves.
//   own_faults: Rule ids of the candidate's own open faults, at most 100.
//   total_symptomatic: Symptomatic zones in scope, the same on every row.
// ---
MATCH (zf:Fault {status: 'open'})-[:ON]->(z:Zone)
WHERE ($rules IS NULL OR EXISTS { MATCH (zf)-[:DETECTED_BY]->(r:Rule) WHERE r.id IN $rules })
  AND ($building IS NULL OR EXISTS {
    MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building {id: $building})
  })
WITH collect(DISTINCT z) AS symptomatic
UNWIND symptomatic AS z
MATCH (z) (()<-[:SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS]-()){1,4} (up)
WITH symptomatic, up, collect(DISTINCT z.id) AS explained
WITH symptomatic, up, explained, COLLECT {
  MATCH (up) (()-[:SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS]->()){1,4} (s:Zone)
  RETURN DISTINCT s.id LIMIT 1000
} AS served
RETURN up.id AS candidate,
       up.primary_label AS label,
       size(explained) AS symptomatic_zones,
       size(served) AS served_zones,
       round(toFloat(size(explained)) / size(served), 3) AS share_symptomatic,
       explained AS zones,
       COLLECT {
         MATCH (up)<-[:ON]-(:Fault {status: 'open'})-[:DETECTED_BY]->(r:Rule)
         RETURN DISTINCT r.id LIMIT 100
       } AS own_faults,
       size(symptomatic) AS total_symptomatic
ORDER BY symptomatic_zones DESC, share_symptomatic DESC, candidate
LIMIT $limit
