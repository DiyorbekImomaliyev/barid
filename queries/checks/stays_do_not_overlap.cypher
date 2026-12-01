// ---
// id: check_stays_do_not_overlap
// title: A room's rented stays do not overlap
// description: >
//   A RoomStay covers the nights from its arrive day up to, not including, its depart day, so
//   a guest may arrive on the day the last one departs. The expected-use rules read a room's
//   state for a night from the one rented stay covering it; a stay that departs before it
//   arrives covers no night, and two rented stays of one room on a common night would make
//   that state ambiguous. Returns violations; zero rows means pass.
// returns:
//   room: Id of the room.
//   stays: Ids of the stay or stays involved.
//   problem: What is wrong.
// ---
MATCH (s:RoomStay)
WHERE s.depart <= s.arrive
OPTIONAL MATCH (s)-[:IN_ROOM]->(r:Room)
RETURN r.id AS room, [s.id] AS stays, 'departs ' + toString(s.depart) + ', not after it arrives' AS problem
LIMIT 100
UNION ALL
MATCH (a:RoomStay {status: 'rented'})-[:IN_ROOM]->(r:Room)<-[:IN_ROOM]-(b:RoomStay {status: 'rented'})
WHERE elementId(a) < elementId(b) AND a.arrive < b.depart AND b.arrive < a.depart
RETURN r.id AS room, [a.id, b.id] AS stays, 'two rented stays share a night' AS problem
LIMIT 100
