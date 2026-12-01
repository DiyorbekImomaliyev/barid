// ---
// id: web_explore_faults
// title: Every fault the detectors recorded, open or ended, with the unit it is on and the zones it shows in
// description: >
//   All faults of the site, oldest first, each with its stored properties, the unit or zone it is
//   on (and that node's kind) and the zones where its symptoms show. The browser's twin colours a
//   zone or a unit by the faults active at the hour it shows.
// returns:
//   props: The fault's stored properties.
//   equipment: Id of the air unit, transfer station or zone the fault is on.
//   equipment_kind: That node's kind (AHU, ETS or Zone).
//   zones: Ids of the zones its symptoms show in, in id order.
// ---
MATCH (f:Fault)
OPTIONAL MATCH (f)-[:ON]->(e)
OPTIONAL MATCH (f)-[:SYMPTOM_IN]->(z:Zone)
WITH f, e, z ORDER BY z.id
WITH f, e, collect(z.id) AS zones
RETURN properties(f) AS props, e.id AS equipment, e.primary_label AS equipment_kind, zones
ORDER BY f.first_seen, f.id
LIMIT 100000
