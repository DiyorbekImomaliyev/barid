// ---
// id: agent_connection
// title: How two things in a building are connected - the shortest paths between them
// description: >
//   The shortest paths between two nodes, named by their ids. By default (through building) a
//   path runs through the building's own relationships only: its places (site, building, floor,
//   zone, room), the cooling supply from the plant down to a room (transfer station, riser, air
//   unit, air box, fan-coil or fresh-air unit), points and meters, the timetable a unit follows,
//   and who uses a room (classes, bookings, hotel stays). With through findings the findings on
//   equipment and zones and the cards raised for them are walked too, so two places can also be
//   linked by a fault seen in both. Relationships are walked either way, except HAS_PART, which
//   is walked downward only, from a whole to its parts: a riser is never the way between two of
//   its fan coils, nor a timetable the way between two units that follow it. It returns every path of the shortest length and, with two groups, every path
//   of the next length too; a path has at most eight hops. The ledger, the calendar, the rules
//   and the daily profiles are left out, so a path reads as the building and not as the
//   paperwork about it.
// params:
//   from:
//     type: string
//     example: LH-R101
//     description: Id of one end, e.g. a room, a zone, a unit, a timetable, a meter, a point, a
//       finding or a card.
//   to:
//     type: string
//     example: DCP-1
//     description: Id of the other end.
//   through:
//     type: string?
//     values: [building, findings]
//     description: building (or null) for the building's own relationships; findings to walk the
//       findings and their cards as well.
//   groups:
//     type: int
//     range: [1, 2]
//     description: How many path lengths to return, the shortest first (1 for the shortest paths only).
//       Each further length can multiply the paths, so two is the most.
//   limit:
//     type: int
//     range: [1, 100]
//     description: Maximum number of paths to return.
// returns:
//   group: 1 for the paths of the shortest length, 2 for the next length, and so on.
//   hops: Relationships on the path.
//   nodes: The path's nodes in order from `from` to `to`, each {id, label, name}.
//   relationships: Each relationship in order, {type, direction}; direction is '->' when it
//     points from the node before it to the node after it, '<-' when it points back.
// ---
MATCH (a:Addressable {id: $from})
MATCH (b:Addressable {id: $to})
OPTIONAL MATCH p = SHORTEST 2 GROUPS (a) (()-[:LOCATED_AT|HAS_FLOOR|HAS_ZONE|HAS_ROOM|SUPPLIES_ETS|SERVES_BUILDING
    |CHW_SUPPLIES|BUFFERS|HAS_PART|FEEDS|SERVES|POINT_OF|METERS|FOLLOWS_SCHEDULE|SCHEDULED_IN|BOOKS|IN_ROOM]-()){1,8} (b)
  WHERE coalesce($through, 'building') = 'building'
WITH a, b, collect(p) AS built
OPTIONAL MATCH p = SHORTEST 2 GROUPS (a) (()-[:LOCATED_AT|HAS_FLOOR|HAS_ZONE|HAS_ROOM|SUPPLIES_ETS|SERVES_BUILDING
    |CHW_SUPPLIES|BUFFERS|HAS_PART|FEEDS|SERVES|POINT_OF|METERS|FOLLOWS_SCHEDULE|SCHEDULED_IN|BOOKS|IN_ROOM
    |ON|SYMPTOM_IN|RAISED_FOR|COVERS]-()){1,8} (b)
  WHERE $through = 'findings'
WITH built, collect(p) AS more
UNWIND built + more AS p
// A whole or a timetable is never the way between two of its own: a path that climbs from a part to its whole and
// straight down to another part (HAS_PART downward only), or goes from a unit to its timetable and on to another
// unit that follows it, is dropped.
WITH p, nodes(p) AS ns, relationships(p) AS rs
WHERE NONE(i IN range(1, size(rs) - 1)
           WHERE type(rs[i - 1]) = type(rs[i])
             AND ((type(rs[i]) = 'HAS_PART' AND startNode(rs[i - 1]) = ns[i] AND startNode(rs[i]) = ns[i])
               OR (type(rs[i]) = 'FOLLOWS_SCHEDULE' AND endNode(rs[i - 1]) = ns[i] AND endNode(rs[i]) = ns[i])))
WITH collect({ns: ns, rs: rs}) AS paths
WITH paths, COLLECT { UNWIND paths AS q RETURN DISTINCT size(q.rs) AS hops ORDER BY hops LIMIT 2 } AS lengths
UNWIND paths AS q
WITH q.ns AS ns, q.rs AS rs, 1 + size([h IN lengths WHERE h < size(q.rs)]) AS group
WHERE group <= $groups
RETURN group,
       size(rs) AS hops,
       [n IN ns | {id: n.id, label: n.primary_label, name: n.name}] AS nodes,
       [i IN range(0, size(rs) - 1) | {type: type(rs[i]),
                                       direction: CASE WHEN startNode(rs[i]) = ns[i] THEN '->' ELSE '<-' END}]
         AS relationships
ORDER BY hops, [n IN ns | n.id], [r IN rs | type(r)]
LIMIT $limit
