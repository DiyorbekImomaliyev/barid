// ---
// id: check_one_card_per_finding
// title: Each finding is on at most one inbox card, and each card is raised for one finding
// description: >
//   An inbox card (InboxItem, id 'C-<finding id>') is RAISED_FOR exactly one finding, and a
//   recurring fault updates its card instead of opening another, so the inbox never shows one
//   problem twice and every decision on a card reaches one finding. A card that groups findings
//   (a hotel's, one per cause) COVERS the rest of its group, and no finding is on two cards
//   either way. Returns violations; zero rows means pass.
// returns:
//   element: Id of the finding or the card.
//   problem: What is wrong.
// ---
MATCH (c:InboxItem)-[:RAISED_FOR|COVERS]->(f)
WITH f, count(c) AS cards
WHERE cards > 1
RETURN f.id AS element, 'a finding with ' + toString(cards) + ' cards' AS problem
LIMIT 100
UNION ALL
MATCH (c:InboxItem)
WITH c, COUNT { (c)-[:RAISED_FOR]->() } AS findings
WHERE findings <> 1
RETURN c.id AS element, 'a card raised for ' + toString(findings) + ' findings' AS problem
LIMIT 100
