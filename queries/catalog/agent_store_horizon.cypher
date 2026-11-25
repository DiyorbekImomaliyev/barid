// ---
// id: agent_store_horizon
// title: The days the store's data covers
// description: >
//   The first and last day of the store's daily energy profiles. The last day is the store's
//   horizon: what "today" is for a session recorded against it, written on its judgments as
//   `as_of`, and the date up to which work orders in the approvals file have happened in it.
// audience: harness
// returns:
//   first_day: First day with a DayProfile, or null in a store without any.
//   last_day: Last day with a DayProfile, or null in a store without any.
// ---
MATCH (d:DayProfile)
RETURN toString(min(d.day)) AS first_day, toString(max(d.day)) AS last_day
LIMIT 1
