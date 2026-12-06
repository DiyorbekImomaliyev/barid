// ---
// id: agent_connection
// title: How two things in a building are connected - the shortest paths between them
// description: >
//   The shortest paths between two nodes, named by their ids, through the building itself: its
//   places (site, building, floor, zone, room), the cooling supply from the plant down to a room
//   (transfer station, air unit, air box, fan-coil or fresh-air unit), points and meters, the
//   findings on equipment and zones with the cards raised for them, and who uses a room
//   (classes, bookings, hotel stays). Relationships are walked either way. It returns every
//   path of the shortest length and, with two groups, every path of the next length too; a path
//   has at most eight hops. The ledger, the calendar, the rules, the schedules and the daily
//   profiles are left out, so a path reads as the building and not as the paperwork about it.
// params:
//   from:
//     type: string
//     example: LH-R101
//     description: Id of one end, e.g. a room, a zone, a unit, a meter, a point, a finding or a card.
//   to:
//     type: string
//     example: DCP-1
//     description: Id of the other end.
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
MATCH p =SHORTEST $groups GROUPS (a) (()-[:LOCATED_AT|HAS_FLOOR|HAS_ZONE|HAS_ROOM|SUPPLIES_ETS|SERVES_BUILDING
  |CHW_SUPPLIES|BUFFERS|HAS_PART|FEEDS|SERVES|POINT_OF|METERS|ON|SYMPTOM_IN|RAISED_FOR|COVERS
  |SCHEDULED_IN|BOOKS|IN_ROOM]-()){1,8} (b)
WITH collect(p) AS paths
WITH paths, COLLECT { UNWIND paths AS q RETURN DISTINCT length(q) AS hops ORDER BY hops LIMIT 2 } AS lengths
UNWIND paths AS p
WITH p, lengths, nodes(p) AS ns, relationships(p) AS rs
RETURN 1 + size([h IN lengths WHERE h < size(rs)]) AS group,
       size(rs) AS hops,
       [n IN ns | {id: n.id, label: n.primary_label, name: n.name}] AS nodes,
       [i IN range(0, size(rs) - 1) | {type: type(rs[i]),
                                       direction: CASE WHEN startNode(rs[i]) = ns[i] THEN '->' ELSE '<-' END}]
         AS relationships
ORDER BY hops, [n IN ns | n.id], [r IN rs | type(r)]
LIMIT $limit
