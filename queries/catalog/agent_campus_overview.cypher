// ---
// id: agent_campus_overview
// title: Buildings on the site, their cooling supply and their fault counts
// description: >
//   The starting point for a campus-wide question. One row per building with its use, floor
//   area, the energy transfer station (ETS) that supplies it with its contracted capacity, how
//   many air-handling units, zones and rooms it has, how many of its rooms are timetabled, and
//   how many open and resolved faults the rules have recorded on equipment or zones inside it.
// params:
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of buildings to return.
// returns:
//   building: Building id.
//   name: Building name.
//   use_type: Use of the building.
//   floor_area_m2: Gross floor area in m2.
//   ets: Id of the ETS that serves the building.
//   contracted_tr: Contracted capacity of that ETS in tons of refrigeration.
//   ahus: Number of AHUs fed by the ETS.
//   zones: Number of zones.
//   rooms: Number of rooms.
//   timetabled_rooms: Rooms with at least one scheduled class.
//   open_faults: Open faults whose symptoms show in the building.
//   resolved_faults: Resolved faults whose symptoms showed in the building.
// ---
MATCH (b:Building)
OPTIONAL MATCH (ets:ETS)-[:SERVES_BUILDING]->(b)
OPTIONAL MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)<-[:SYMPTOM_IN]-(f:Fault)
WITH b, ets,
     count(DISTINCT CASE WHEN f.status = 'open' THEN f END) AS open_faults,
     count(DISTINCT CASE WHEN f.status = 'resolved' THEN f END) AS resolved_faults
RETURN b.id AS building,
       b.name AS name,
       b.use_type AS use_type,
       b.floor_area_m2 AS floor_area_m2,
       ets.id AS ets,
       ets.contracted_tr AS contracted_tr,
       COUNT { MATCH (ets)-[:CHW_SUPPLIES]->(:AHU) } AS ahus,
       COUNT { MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone) } AS zones,
       COUNT { MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)-[:HAS_ROOM]->(:Room) } AS rooms,
       COUNT {
         MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)-[:HAS_ROOM]->(r:Room)
         WHERE EXISTS { (r)<-[:SCHEDULED_IN]-(:Course) }
       } AS timetabled_rooms,
       open_faults,
       resolved_faults
ORDER BY building
LIMIT $limit
