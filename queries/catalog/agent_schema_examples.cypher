// ---
// id: agent_schema_examples
// title: Example values of the twin's enum-like properties
// description: >
//   The values the store actually holds for the properties a question filters on: rule ids,
//   room uses, finding states, severity levels and diagnoses, card states, feedback kinds,
//   event kinds, meter kinds, day types and seasons, intervention states and M&V verdicts.
//   Explore shows them beside get_schema (which lists the labels), the enhanced schema, so a
//   free statement filters on a value that exists instead of guessing one ('Open' or 'OPEN'
//   for 'open'). Day types and seasons are read from the first meter's days, since every
//   meter's days follow the same calendar. A property no node of the store carries is left
//   out. Stay states are not read: thousands of stays would cost more than the budget, and
//   agent_room_stays names them.
// audience: harness
// returns:
//   label: The label that carries the property.
//   property: The property.
//   values: Its distinct values in the store, sorted, at most 50.
// ---
OPTIONAL MATCH (m:Meter)
WITH m ORDER BY m.id LIMIT 1
WITH [
  {label: 'Rule', property: 'id', values: COLLECT { MATCH (r:Rule) RETURN r.id AS v ORDER BY v LIMIT 50 }},
  {label: 'Room', property: 'use', values: COLLECT {
    MATCH (r:Room) WHERE r.use IS NOT NULL RETURN DISTINCT r.use AS v ORDER BY v LIMIT 50 }},
  {label: 'Fault', property: 'status', values: COLLECT {
    MATCH (f:Fault) RETURN DISTINCT f.status AS v ORDER BY v LIMIT 50 }},
  {label: 'Fault', property: 'severity_level', values: COLLECT {
    MATCH (f:Fault) WHERE f.severity_level IS NOT NULL
    RETURN DISTINCT f.severity_level AS v ORDER BY v LIMIT 50 }},
  {label: 'Fault', property: 'diagnosis', values: COLLECT {
    MATCH (f:Fault) WHERE f.diagnosis IS NOT NULL RETURN DISTINCT f.diagnosis AS v ORDER BY v LIMIT 50 }},
  {label: 'InboxItem', property: 'state', values: COLLECT {
    MATCH (c:InboxItem) RETURN DISTINCT c.state AS v ORDER BY v LIMIT 50 }},
  {label: 'Feedback', property: 'kind', values: COLLECT {
    MATCH (f:Feedback) RETURN DISTINCT f.kind AS v ORDER BY v LIMIT 50 }},
  {label: 'Event', property: 'kind', values: COLLECT {
    MATCH (e:Event) RETURN DISTINCT e.kind AS v ORDER BY v LIMIT 50 }},
  {label: 'Meter', property: 'kind', values: COLLECT {
    MATCH (meter:Meter) RETURN DISTINCT meter.kind AS v ORDER BY v LIMIT 50 }},
  {label: 'DayProfile', property: 'day_type', values: COLLECT {
    MATCH (m)-[:HAS_DAY]->(d:DayProfile) RETURN DISTINCT d.day_type AS v ORDER BY v LIMIT 50 }},
  {label: 'DayProfile', property: 'season', values: COLLECT {
    MATCH (m)-[:HAS_DAY]->(d:DayProfile) RETURN DISTINCT d.season AS v ORDER BY v LIMIT 50 }},
  {label: 'Intervention', property: 'status', values: COLLECT {
    MATCH (i:Intervention) RETURN DISTINCT i.status AS v ORDER BY v LIMIT 50 }},
  {label: 'Outcome', property: 'verdict', values: COLLECT {
    MATCH (o:Outcome) RETURN DISTINCT o.verdict AS v ORDER BY v LIMIT 50 }}
] AS examples
UNWIND examples AS e
WITH e WHERE size(e.values) > 0
RETURN e.label AS label, e.property AS property, e.values AS values
ORDER BY label, property
LIMIT 50
