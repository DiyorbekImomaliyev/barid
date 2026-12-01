// ---
// id: check_guest_room_is_room
// title: Every guest room is also a Room and has a room number
// description: >
//   A hotel guest room is written as (:GuestRoom:Room): the Room label carries its key and
//   lets HAS_ROOM, IN_ROOM and every room rule reach it, and the number is how the front desk
//   names it. The second label is written explicitly (implied labels are a preview feature),
//   so this check proves it. Returns violations; zero rows means pass.
// returns:
//   guest_room: Id of the guest room, or null when it has none.
//   is_room: Whether it also carries Room.
//   number: Its room number, or null.
// ---
MATCH (g:GuestRoom)
WHERE NOT g:Room OR g.number IS NULL OR trim(g.number) = ''
RETURN g.id AS guest_room, g:Room AS is_room, g.number AS number
LIMIT 100
