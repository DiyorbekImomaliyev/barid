// ---
// id: check_no_personal_data
// title: No store holds a guest's personal data
// description: >
//   Hotel feeds carry room state and counts only (Qatar PDPPL): a RoomStay holds its id,
//   status, arrive and depart days and a guest count, nothing else; and no node or
//   relationship anywhere has a property named like personal data (a guest or booking field,
//   an email, phone, passport or nationality). RoomStay.guests is the one allowed count.
//   Returns violations; zero rows means pass.
// returns:
//   element: Id of the node, or the relationship type.
//   label: Primary label of the node, or null for a relationship.
//   property: The property that should not be there.
// ---
MATCH (n)
UNWIND keys(n) AS property
WITH n, property, toLower(property) AS key
WHERE (n:RoomStay AND NOT property IN ['id', 'primary_label', 'status', 'arrive', 'depart', 'guests'])
   OR (NOT (n:RoomStay AND property = 'guests')
       AND (key STARTS WITH 'guest' OR key STARTS WITH 'booking'
            OR any(word IN ['email', 'phone', 'passport', 'nationality'] WHERE key CONTAINS word)))
RETURN n.id AS element, n.primary_label AS label, property
LIMIT 100
UNION ALL
MATCH ()-[r]->()
UNWIND keys(r) AS property
WITH r, property, toLower(property) AS key
WHERE key STARTS WITH 'guest' OR key STARTS WITH 'booking'
   OR any(word IN ['email', 'phone', 'passport', 'nationality'] WHERE key CONTAINS word)
RETURN type(r) AS element, null AS label, property
LIMIT 100
