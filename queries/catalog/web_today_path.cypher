// ---
// id: web_today_path
// title: The evidence path behind one inbox card, from the cooling plant to the rooms
// description: >
//   One row per step of the path Review draws for a card, walked from every finding the card
//   stands for (the one it is RAISED_FOR and, on a card that groups findings, those it COVERS):
//   the chain that supplies what each finding is on (cooling plant, transfer station, air or
//   fan-coil units, air boxes), one step per kind holding every unit of that kind on any chain;
//   then the zones the findings are on or show symptoms in, their rooms, the rules that found
//   them and the findings themselves (how many, first and last seen, their episodes and active
//   hours summed). Each chain is the shortest supply path from a place up to a cooling plant, at
//   most six hops; where two are equally short (a guest room's fan-coil unit and its corridor's
//   fresh-air unit), the first by the kinds of the units on it, then by their ids. A unit no
//   plant supplies is a chain of one. So a card about 72 guest rooms draws their 72 fan coils.
// params:
//   card: Card id.
// returns:
//   step: Position on the path, 1 first.
//   kind: CoolingPlant, ETS, AHU, MAU, FCU, VAV, Zone, Rooms, Rule or Finding.
//   ids: The ids at this step, in id order; a Rule step leads with the rule of the finding the card is raised for.
//   name: The step's name when it holds one node, or null.
//   detail: The step's facts that Review shows (null when it has none); a Finding step's cover every finding of the card.
// ---
MATCH (c:InboxItem {id: $card})-[:RAISED_FOR]->(f:Finding)
MATCH (c)-[:RAISED_FOR|COVERS]->(x:Finding)
OPTIONAL MATCH (x)-[:ON]->(unit)
WITH c, f, collect(DISTINCT unit) AS units
UNWIND CASE WHEN size(units) = 0 THEN [null] ELSE units END AS unit
OPTIONAL MATCH up = ALL SHORTEST (unit) (()<-[:SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES]-()){1,6} (:CoolingPlant)
WITH c, f, unit, up
ORDER BY [n IN nodes(up) | n.primary_label], [n IN nodes(up) | n.id]
WITH c, f, unit, head(collect(up)) AS up
WITH c, f, CASE WHEN up IS NULL THEN [x IN [unit] WHERE x IS NOT NULL] ELSE reverse(nodes(up)) END AS chain
UNWIND CASE WHEN size(chain) = 0 THEN [null] ELSE range(0, size(chain) - 1) END AS depth
WITH c, f, depth, CASE WHEN chain[depth]:Zone THEN null ELSE chain[depth] END AS n
ORDER BY n.id
WITH c, f, n.primary_label AS kind, min(depth) AS at, collect(DISTINCT n) AS nodes
ORDER BY at, kind
WITH c, f, [s IN collect({kind: kind, nodes: nodes}) WHERE s.kind IS NOT NULL] AS supply
OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
WITH c, f, r, supply,
     COLLECT { MATCH (c)-[:RAISED_FOR|COVERS]->(x:Finding) RETURN x ORDER BY x.id LIMIT 5000 } AS findings,
     COLLECT { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:DETECTED_BY]->(other:Rule)
               RETURN DISTINCT other.id ORDER BY other.id LIMIT 20 } AS rules,
     COLLECT { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:ON|SYMPTOM_IN]->(z:Zone)
               RETURN DISTINCT z ORDER BY z.id LIMIT 2000 } AS zones,
     COLLECT { MATCH (c)-[:RAISED_FOR|COVERS]->(:Finding)-[:ON|SYMPTOM_IN]->(:Zone)-[:HAS_ROOM]->(room:Room)
               RETURN DISTINCT room ORDER BY room.id LIMIT 2000 } AS rooms
WITH f, r, rooms,
     [s IN supply | {kind: s.kind, ids: [n IN s.nodes | n.id],
                     name: CASE WHEN size(s.nodes) = 1 THEN s.nodes[0].name ELSE null END,
                     detail: CASE s.kind
                       WHEN 'CoolingPlant' THEN {capacity_tr: s.nodes[0].capacity_tr}
                       WHEN 'ETS' THEN {contracted_tr: s.nodes[0].contracted_tr, design_delta_t_c: s.nodes[0].design_delta_t_c}
                       WHEN 'AHU' THEN {schedule: s.nodes[0].schedule, outdoor_air: s.nodes[0].outdoor_air}
                       ELSE null END}]
     + CASE WHEN size(zones) = 0 THEN []
         ELSE [{kind: 'Zone', ids: [z IN zones | z.id], name: CASE WHEN size(zones) = 1 THEN zones[0].name ELSE null END,
                detail: {setpoint_c: zones[0].setpoint_c, unoccupied_setpoint_c: zones[0].unoccupied_setpoint_c}}] END
     + CASE WHEN size(rooms) = 0 THEN []
         ELSE [{kind: 'Rooms', ids: [x IN rooms | x.id], name: null,
                detail: {rooms: size(rooms), uses: reduce(u = [], x IN rooms |
                  CASE WHEN x.use IS NULL OR x.use IN u THEN u ELSE u + x.use END)}}] END
     + CASE WHEN r IS NULL THEN []
         ELSE [{kind: 'Rule', ids: [r.id] + [other IN rules WHERE other <> r.id], name: r.title,
                detail: {symptom: r.symptom}}] END
     + [{kind: 'Finding', ids: [x IN findings | x.id], name: null,
         detail: {findings: size(findings),
                  first_seen: toString(reduce(seen = null, x IN findings |
                    CASE WHEN seen IS NULL OR x.first_seen < seen THEN x.first_seen ELSE seen END)),
                  last_seen: toString(reduce(seen = null, x IN findings |
                    CASE WHEN seen IS NULL OR x.last_seen > seen THEN x.last_seen ELSE seen END)),
                  active_hours: round(reduce(m = 0, x IN findings | m + coalesce(x.active_minutes, 0)) / 60.0, 1),
                  episodes: reduce(n = 0, x IN findings | n + coalesce(x.episodes, 0))}}] AS hops
UNWIND range(0, size(hops) - 1) AS i
RETURN i + 1 AS step, hops[i].kind AS kind, hops[i].ids AS ids, hops[i].name AS name, hops[i].detail AS detail
ORDER BY step
LIMIT 20
