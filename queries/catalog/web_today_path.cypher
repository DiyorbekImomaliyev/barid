// ---
// id: web_today_path
// title: The evidence path behind one inbox card, from the cooling plant to the rooms
// description: >
//   One row per step of the path Review draws for a card: the chain that supplies what the
//   finding is on (cooling plant, transfer station, air unit, air box, zone), then the card's
//   zones and their rooms where the chain does not end in them, then the rule that found it and
//   the finding itself. The chain is the shortest supply path from the unit up to a cooling plant,
//   at most six hops; where two are equally short (a guest room's fan-coil unit and its corridor's
//   fresh-air unit), the first by the kinds of the units on it, then by their ids. A unit no plant
//   supplies is a chain of one.
// params:
//   card: Card id.
// returns:
//   step: Position on the path, 1 first.
//   kind: CoolingPlant, ETS, AHU, MAU, FCU, VAV, Zone, Rooms, Rule or Finding.
//   ids: The ids at this step, in id order.
//   name: The step's name, or null.
//   detail: The step's facts that Review shows (null when it has none).
// ---
MATCH (c:InboxItem {id: $card})-[:RAISED_FOR]->(f:Finding)
OPTIONAL MATCH (f)-[:ON]->(unit)
OPTIONAL MATCH up = ALL SHORTEST (unit) (()<-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES]-()){1,6} (:CoolingPlant)
WITH c, f, unit, up
ORDER BY [n IN nodes(up) | n.primary_label], [n IN nodes(up) | n.id]
WITH c, f, unit, head(collect(up)) AS up
OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
OPTIONAL MATCH (z:Zone)
WHERE z.id IN coalesce(c.zones, [])
OPTIONAL MATCH (z)-[:HAS_ROOM]->(room:Room)
WITH c, f, unit, up, r, z, room
ORDER BY z.id, room.id
WITH c, f, unit, up, r, collect(DISTINCT z) AS zones, collect(DISTINCT room) AS rooms
WITH c, f, r, zones, rooms,
     CASE WHEN up IS NULL THEN [x IN [unit] WHERE x IS NOT NULL] ELSE reverse(nodes(up)) END AS chain
WITH c, f, r, zones, rooms, chain,
     size(chain) > 0 AND chain[size(chain) - 1]:Zone AND size(zones) = 1 AND chain[size(chain) - 1] = zones[0] AS ends_in_zone
WITH f, r, rooms,
     [n IN chain | {kind: n.primary_label, ids: [n.id], name: n.name,
                    detail: CASE n.primary_label
                      WHEN 'CoolingPlant' THEN {capacity_tr: n.capacity_tr}
                      WHEN 'ETS' THEN {contracted_tr: n.contracted_tr, design_delta_t_c: n.design_delta_t_c}
                      WHEN 'AHU' THEN {schedule: n.schedule, outdoor_air: n.outdoor_air}
                      WHEN 'Zone' THEN {setpoint_c: n.setpoint_c, unoccupied_setpoint_c: n.unoccupied_setpoint_c}
                      ELSE null END}]
     + CASE WHEN ends_in_zone OR size(zones) = 0 THEN []
         ELSE [{kind: 'Zone', ids: [z IN zones | z.id], name: null,
                detail: {setpoint_c: zones[0].setpoint_c, unoccupied_setpoint_c: zones[0].unoccupied_setpoint_c}}] END
     + CASE WHEN size(rooms) = 0 THEN []
         ELSE [{kind: 'Rooms', ids: [x IN rooms | x.id], name: null,
                detail: {rooms: size(rooms), uses: reduce(u = [], x IN rooms |
                  CASE WHEN x.use IS NULL OR x.use IN u THEN u ELSE u + x.use END)}}] END
     + CASE WHEN r IS NULL THEN []
         ELSE [{kind: 'Rule', ids: [r.id], name: r.title, detail: {symptom: r.symptom}}] END
     + [{kind: 'Finding', ids: [f.id], name: null,
         detail: {first_seen: toString(f.first_seen), last_seen: toString(f.last_seen),
                  active_hours: round(f.active_minutes / 60.0, 1), episodes: f.episodes}}] AS hops
UNWIND range(0, size(hops) - 1) AS i
RETURN i + 1 AS step, hops[i].kind AS kind, hops[i].ids AS ids, hops[i].name AS name, hops[i].detail AS detail
ORDER BY step
LIMIT 20
