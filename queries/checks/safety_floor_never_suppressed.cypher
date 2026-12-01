// ---
// id: check_safety_floor_never_suppressed
// title: A safety-floor finding is never suppressed
// description: >
//   Rules marked safety_floor (the humidity guard and every comfort-breach rule) protect
//   people and the building: feedback may rank their findings lower, never hide them. So no
//   inbox card raised for a finding detected by such a rule is in state 'suppressed' or names a
//   note that suppresses it. Returns violations; zero rows means pass.
// returns:
//   card: Id of the suppressed card.
//   finding: Id of its finding.
//   rule: Id of the safety-floor rule.
// ---
MATCH (c:InboxItem)-[:RAISED_FOR|COVERS]->(f)-[:DETECTED_BY]->(r:Rule)
WHERE r.safety_floor = true AND (c.state = 'suppressed' OR c.suppressed_by IS NOT NULL)
RETURN c.id AS card, f.id AS finding, r.id AS rule
LIMIT 100
