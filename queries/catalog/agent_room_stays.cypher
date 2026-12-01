// ---
// id: agent_room_stays
// title: Guest-room stays over a window - rented or out of order, with their dates and head count
// description: >
//   The stays of a guest room, or of every room of a zone, floor or building, with a night from
//   since to until: rented stays and out-of-order blocks, as the hotel's property-management
//   system states them. A stay covers the nights from its arrive day up to, not including, its
//   depart day. No guest identity is held. A night with no stay is vacant only inside the room's
//   known nights (known_from to known_until); outside them nothing has been imported. A campus
//   store has no stays and returns no rows.
// params:
//   space:
//     type: string
//     description: Room, Zone, Floor or Building id.
//   since:
//     type: date
//     example: '2025-03-01'
//     description: First night (local date, YYYY-MM-DD).
//   until:
//     type: date
//     example: '2025-03-01'
//     description: Last night (local date, YYYY-MM-DD).
//   limit:
//     type: int
//     range: [1, 500]
//     description: Maximum number of stays to return.
// returns:
//   room: Guest room id.
//   number: Room number, as the hotel and its PMS name it.
//   stay: RoomStay id (the room and the arrival day; never a booking number).
//   status: rented or out_of_order.
//   arrive: First night of the stay (local date).
//   depart: Day the stay ends (local date; not a night of the stay).
//   nights: Nights in the stay.
//   guests: Head count of a rented stay, when the PMS states one.
//   known_from: First night the room's stays are known for, or null when none was imported.
//   known_until: Last night the room's stays are known for.
// ---
MATCH (x:Addressable {id: $space})
WHERE x:Room OR x:Zone OR x:Floor OR x:Building
MATCH (x) (()-[:HAS_FLOOR|HAS_ZONE|HAS_ROOM]->()){0,3} (r:Room)
MATCH (r)<-[:IN_ROOM]-(s:RoomStay)
WHERE s.arrive <= date($until) AND s.depart > date($since)
RETURN r.id AS room,
       r.number AS number,
       s.id AS stay,
       s.status AS status,
       toString(s.arrive) AS arrive,
       toString(s.depart) AS depart,
       duration.inDays(s.arrive, s.depart).days AS nights,
       s.guests AS guests,
       toString(r.stays_from) AS known_from,
       toString(r.stays_until) AS known_until
ORDER BY room, arrive, stay
LIMIT $limit
