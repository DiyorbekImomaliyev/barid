// ---
// id: check_fault_resolution
// title: A fault's status and resolved_at agree
// description: >
//   A resolved fault carries resolved_at, the moment its condition last cleared, which is no
//   earlier than its last_seen; an open fault carries none, and no fault has any other status.
//   Interfaces show a fault's lifetime from first_seen to resolved_at, so a resolved fault
//   without one, or an open fault with one, would be drawn wrongly.
//   Returns violations; zero rows means pass.
// ---
MATCH (f:Fault)
WHERE NOT coalesce(f.status, '') IN ['open', 'resolved']
   OR (f.status = 'resolved' AND f.resolved_at IS NULL)
   OR (f.status = 'open' AND f.resolved_at IS NOT NULL)
   OR (f.resolved_at IS NOT NULL AND f.resolved_at < f.last_seen)
RETURN f.id AS fault, f.status AS status, f.last_seen AS last_seen, f.resolved_at AS resolved_at
LIMIT 100
