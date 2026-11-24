// ---
// id: agent_equipment
// title: One piece of equipment, zone or room in its place - what supplies it, what it serves, its points and faults
// description: >
//   Places one entity in the cooling topology. For equipment it lists every unit upstream of
//   it (at most four hops back towards the district plant) and every zone downstream (at most
//   four hops), with those zones' rooms; for a zone or a room, the units that serve it. It
//   also lists the entity's points by Brick class (no readings: raw series stay in Parquet),
//   the chilled-water meter of its building, and the faults recorded on it.
// params:
//   id: Id of the equipment, zone or room.
// returns:
//   id: The entity's id.
//   label: Its label.
//   name: Its name, when it has one.
//   properties: Its stored properties.
//   upstream: Units upstream of it (and, for a room, its zone).
//   downstream_zones: Zones downstream of it, each with its rooms.
//   points: Its points [{id, brick_class, unit}].
//   building: Building it belongs to.
//   chw_meter: Chilled-water meter of that building.
//   faults: Faults on it [{fault, rule, status, severity}].
// ---
MATCH (e {id: $id})
WHERE e:CoolingPlant OR e:ETS OR e:AHU OR e:VAV OR e:FCU OR e:Zone OR e:Room OR e:Building
OPTIONAL MATCH (b:Building)-[:HAS_FLOOR|HAS_ZONE|HAS_ROOM*1..3]->(e)
OPTIONAL MATCH (served:Building)<-[:SERVES_BUILDING]-(:ETS)-[:CHW_SUPPLIES]->(e)
OPTIONAL MATCH (direct:Building)<-[:SERVES_BUILDING]-(e)
WITH e, coalesce(b, served, direct, CASE WHEN e:Building THEN e END) AS building
RETURN e.id AS id,
       labels(e)[0] AS label,
       e.name AS name,
       properties(e) AS properties,
       COLLECT {
         MATCH (up)-[:SUPPLIES_ETS|SERVES_BUILDING|CHW_SUPPLIES|FEEDS|SERVES|HAS_ROOM*1..5]->(e)
         RETURN DISTINCT up.id ORDER BY up.id
       } AS upstream,
       COLLECT {
         MATCH (e)-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES*1..4]->(z:Zone)
         RETURN DISTINCT {zone: z.id, rooms: COLLECT { MATCH (z)-[:HAS_ROOM]->(r:Room) RETURN r.id ORDER BY r.id }}
         ORDER BY z.id
       } AS downstream_zones,
       COLLECT {
         MATCH (p:Point)-[:POINT_OF]->(e)
         RETURN p {.id, .brick_class, .unit} ORDER BY p.id
       } AS points,
       building.id AS building,
       COLLECT {
         MATCH (m:Meter {kind: 'chilledwater'})-[:METERS]->(building)
         RETURN m.id
       }[0] AS chw_meter,
       COLLECT {
         MATCH (f:Fault)-[:ON]->(e)
         RETURN {fault: f.id, rule: f.rule_id, status: f.status, severity: f.severity}
         ORDER BY f.severity DESC, f.id
       } AS faults
LIMIT 1
