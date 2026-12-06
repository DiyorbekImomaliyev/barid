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
//   id:
//     type: string
//     description: Id of the equipment, zone or room.
// returns:
//   id: The entity's id.
//   label: Its primary label, its most specific kind.
//   name: Its name, when it has one.
//   properties: Its stored properties.
//   upstream: Units upstream of it (and, for a room, its zone), at most 100.
//   downstream_zones: Zones downstream of it, each with its rooms; at most 1000 zones (a site's
//     zones) of at most 100 rooms.
//   points: Its points [{id, brick_class, unit}], at most 100.
//   building: Building it belongs to.
//   chw_meter: Chilled-water meter of that building.
//   faults: Faults on it [{fault, rule, status, severity}], the 1000 most severe.
// ---
MATCH (e:Addressable {id: $id})
WHERE e:CoolingPlant OR e:ETS OR e:AHU OR e:VAV OR e:FCU OR e:Zone OR e:Room OR e:Building
OPTIONAL MATCH (e) (()<-[:HAS_FLOOR|HAS_ZONE|HAS_ROOM]-()){1,3} (b:Building)
OPTIONAL MATCH (e)<-[:CHW_SUPPLIES]-(:ETS)-[:SERVES_BUILDING]->(served:Building)
OPTIONAL MATCH (e)-[:SERVES_BUILDING]->(direct:Building)
WITH e, coalesce(b, served, direct, CASE WHEN e:Building THEN e END) AS building
RETURN e.id AS id,
       e.primary_label AS label,
       e.name AS name,
       {k IN keys(e) WHERE k <> 'primary_label' | k: e[k]} AS properties,
       COLLECT {
         MATCH (e) (()<-[:SUPPLIES_ETS|SERVES_BUILDING|CHW_SUPPLIES|FEEDS|SERVES|HAS_ROOM]-()){1,5} (up)
         RETURN DISTINCT up.id ORDER BY up.id LIMIT 100
       } AS upstream,
       COLLECT {
         MATCH (e) (()-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES]->()){1,4} (z:Zone)
         WITH DISTINCT z ORDER BY z.id LIMIT 1000
         RETURN {zone: z.id, rooms: COLLECT { MATCH (z)-[:HAS_ROOM]->(r:Room) RETURN r.id ORDER BY r.id LIMIT 100 }}
       } AS downstream_zones,
       COLLECT {
         MATCH (e)<-[:POINT_OF]-(p:Point)
         RETURN p {.id, .brick_class, .unit} ORDER BY p.id LIMIT 100
       } AS points,
       building.id AS building,
       COLLECT {
         MATCH (building)<-[:METERS]-(m:Meter {kind: 'chilledwater'})
         RETURN m.id ORDER BY m.id LIMIT 1
       }[0] AS chw_meter,
       COLLECT {
         MATCH (e)<-[:ON]-(f:Fault)
         RETURN {fault: f.id, rule: f.rule_id, status: f.status, severity: f.severity}
         ORDER BY f.severity DESC, f.id LIMIT 1000
       } AS faults
LIMIT 1
