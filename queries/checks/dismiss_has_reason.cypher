// ---
// id: check_dismiss_has_reason
// title: Every dismissal gives a reason from the pick-list
// description: >
//   Dismissing a card is a judgment about the finding, and the reason decides what learns
//   from it: 'expected_use' (the building was meant to run then), 'already_fixed', 'wrong'
//   (a false alarm) or 'not_now'. A dismiss Decision without one of these codes cannot be
//   counted or learned from. Returns violations; zero rows means pass.
// returns:
//   decision: Id of the decision.
//   reason_code: Its reason code, or null.
// ---
MATCH (d:Decision {kind: 'dismiss'})
WHERE d.reason_code IS NULL OR NOT d.reason_code IN ['expected_use', 'already_fixed', 'wrong', 'not_now']
RETURN d.id AS decision, d.reason_code AS reason_code
LIMIT 100
