// ---
// id: check_meter_unattached
// title: Every meter measures a building, a plant or an air-handling unit
// description: >
//   A meter with no METERS edge cannot be attributed: M&V would have no building to verify
//   savings for, and the agent could not walk from an anomaly in its readings to the
//   equipment behind it. Returns violations; zero rows means pass.
// ---
MATCH (m:Meter)
WHERE NOT EXISTS { MATCH (m)-[:METERS]->(target) WHERE target:Building OR target:CoolingPlant OR target:Chiller OR target:ETS OR target:AHU }
RETURN m.id AS meter
LIMIT 100
