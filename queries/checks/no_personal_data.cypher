// ---
// id: check_no_personal_data
// title: No store holds a guest's personal data
// description: >
//   Hotel feeds carry room state and counts only (Qatar PDPPL): a RoomStay holds its id,
//   status, arrive and depart days and a guest count, nothing else; and no node or
//   relationship anywhere has a property named like personal data: a guest, booking,
//   reservation, confirmation or contact field, a name part, an email, phone, passport,
//   nationality, birth date, gender, folio, loyalty or payment field. RoomStay.guests is the one
//   allowed count. A free-text field cannot be told apart by its name, so the importers'
//   allow-lists keep those out. Returns violations; zero rows means pass.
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
       AND (any(prefix IN ['guest', 'booking', 'reservation', 'confirmation', 'contact'] WHERE key STARTS WITH prefix)
            OR any(word IN ['email', 'phone', 'passport', 'nationality', 'surname', 'first_name', 'firstname',
                            'last_name', 'lastname', 'birth', 'gender', 'folio', 'loyalty', 'payment']
                   WHERE key CONTAINS word)))
RETURN n.id AS element, n.primary_label AS label, property
LIMIT 100
UNION ALL
MATCH ()-[r]->()
UNWIND keys(r) AS property
WITH r, property, toLower(property) AS key
WHERE any(prefix IN ['guest', 'booking', 'reservation', 'confirmation', 'contact'] WHERE key STARTS WITH prefix)
   OR any(word IN ['email', 'phone', 'passport', 'nationality', 'surname', 'first_name', 'firstname',
                   'last_name', 'lastname', 'birth', 'gender', 'folio', 'loyalty', 'payment']
          WHERE key CONTAINS word)
RETURN type(r) AS element, null AS label, property
LIMIT 100
