// ---
// id: fdd_blast_radius
// title: Upstream equipment ranked by how much more often than chance its zones show symptoms
// description: >
//   Root-cause triage across the topology. It starts from every zone that has an open fault
//   of its own (a zone rule such as zone_too_cold or zone_overcooled_unscheduled), optionally
//   only from some rules and in one building, and walks upstream along the air and
//   chilled-water distribution (VAV box or fan-coil unit, AHU, energy transfer station,
//   cooling plant; at most four hops). Every unit reached is measured against chance: its lift
//   is the share of the zones it serves that show symptoms over the share of all zones in scope
//   that do, so a unit at the trunk of the tree, which serves every symptomatic zone and every
//   quiet one, scores about 1 however many symptoms it sits above. Shared suspects rank first:
//   units above two or more symptomatic zones that either show symptoms in more of their zones
//   than chance would give by at least one standard deviation (binomial) or have open faults of
//   their own, since a unit both upstream of the symptoms and faulty itself is the likeliest
//   cause. Then the units above a single symptomatic zone, then the units no worse than chance;
//   within each, by lift, then by more symptomatic zones, fewer served and id.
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
//   lift: share_symptomatic over the share of the zones in scope that are symptomatic; about 1 is chance.
//   expected_zones: How many of the zones it serves would be symptomatic by chance, at the scope's share.
//   evidence: shared (a suspect for two or more symptomatic zones), single (above one symptomatic zone) or chance (no more symptomatic zones than chance gives).
//   zones: The symptomatic zones it serves.
//   own_faults: Rule ids of the candidate's own open faults, at most 100.
//   total_symptomatic: Symptomatic zones in scope, the same on every row.
//   scope_zones: Zones in scope (the building's, or every zone), the same on every row.
// ---
MATCH (zf:Fault {status: 'open'})-[:ON]->(z:Zone)
WHERE ($rules IS NULL OR EXISTS { MATCH (zf)-[:DETECTED_BY]->(r:Rule) WHERE r.id IN $rules })
  AND ($building IS NULL OR EXISTS {
    MATCH (z)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building {id: $building})
  })
WITH collect(DISTINCT z) AS symptomatic
WITH symptomatic,
     CASE WHEN $building IS NULL THEN COUNT { MATCH (z:Zone) }
          ELSE COUNT { MATCH (:Building {id: $building})-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(z:Zone) }
     END AS scope
UNWIND symptomatic AS z
MATCH (z) (()<-[:SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS]-()){1,4} (up)
WITH symptomatic, scope, up, collect(DISTINCT z.id) AS explained
WITH symptomatic, scope, up, explained, COLLECT {
  MATCH (up) (()-[:SERVES|FEEDS|CHW_SUPPLIES|SUPPLIES_ETS]->()){1,4} (s:Zone)
  RETURN DISTINCT s.id LIMIT 1000
} AS served, COLLECT {
  MATCH (up)<-[:ON]-(:Fault {status: 'open'})-[:DETECTED_BY]->(r:Rule) RETURN DISTINCT r.id LIMIT 100
} AS own
WITH symptomatic, scope, up, explained, served, own,
     toFloat(size(symptomatic)) / scope AS base
WITH symptomatic, scope, up, explained, served, own, base,
     size(served) * base AS expected,
     toFloat(size(explained)) / size(served) / base AS lift
WITH symptomatic, scope, up, explained, served, own, expected, lift,
     CASE WHEN size(explained) >= 2
               AND (size(own) > 0 OR size(explained) - expected >= sqrt(expected * (1 - base))) THEN 'shared'
          WHEN size(explained) = 1 THEN 'single'
          ELSE 'chance' END AS evidence
RETURN up.id AS candidate,
       up.primary_label AS label,
       size(explained) AS symptomatic_zones,
       size(served) AS served_zones,
       round(toFloat(size(explained)) / size(served), 3) AS share_symptomatic,
       round(lift, 2) AS lift,
       round(expected, 1) AS expected_zones,
       evidence,
       explained AS zones,
       own AS own_faults,
       size(symptomatic) AS total_symptomatic,
       scope AS scope_zones
ORDER BY CASE evidence WHEN 'shared' THEN 0 WHEN 'single' THEN 1 ELSE 2 END, lift DESC,
         symptomatic_zones DESC, served_zones, candidate
LIMIT $limit
