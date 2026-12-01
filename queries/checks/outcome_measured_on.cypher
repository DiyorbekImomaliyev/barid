// ---
// id: check_outcome_measured_on
// title: Every outcome is measured on exactly one meter
// description: >
//   A verified saving is read on one meter, linked (Outcome)-[:MEASURED_ON]->(Meter), so the
//   agent, the trace and the savings view reach the meter by a relationship, never by
//   matching an id. The Outcome's own meter field, kept for display, names the same meter.
//   Returns violations; zero rows means pass.
// returns:
//   outcome: Id of the outcome.
//   meters: Ids of the meters it is measured on (at most 3 listed).
//   problem: What is wrong.
// ---
MATCH (o:Outcome)
WITH o, COLLECT { MATCH (o)-[:MEASURED_ON]->(m:Meter) RETURN m.id ORDER BY m.id LIMIT 3 } AS meters
WHERE size(meters) <> 1 OR (o.meter IS NOT NULL AND o.meter <> meters[0])
RETURN o.id AS outcome, meters,
       CASE WHEN size(meters) = 0 THEN 'measured on no meter'
         WHEN size(meters) > 1 THEN 'measured on several meters'
         ELSE 'its meter field names ' + o.meter END AS problem
LIMIT 100
