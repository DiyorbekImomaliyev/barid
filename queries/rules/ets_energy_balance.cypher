// ---
// id: ets_energy_balance
// title: Bind the energy-balance rule at each energy transfer station
// description: >
//   One row per ETS that serves exactly one building and exposes chilled-water supply and
//   return temperatures and a chilled-water flow sensor, where that building has exactly one
//   whole-building chilled-water meter (a meter with no branch). The heat the flow and
//   temperatures show is compared with the meter's. Unreliable points are never bound.
// phrase: meters disagree on cooling delivered
// safety_floor: false
// params:
//   equipment: List of ETS ids to bind, or null for every ETS.
// returns:
//   equipment: ETS id.
//   roles: Role to Point.stream_id (chw_meter is the Meter id, which is its stream).
//   params: building (the building served) and tz (the site time zone).
// ---
MATCH (ets:ETS)
WHERE $equipment IS NULL OR ets.id IN $equipment
WITH ets, COLLECT {
  MATCH (ets)-[:SERVES_BUILDING]->(b:Building)
  RETURN b ORDER BY b.id LIMIT 2
} AS buildings
WHERE size(buildings) = 1
WITH ets, buildings[0] AS b
WITH ets, b, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ets)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class} ORDER BY p.id LIMIT 50
} AS points, COLLECT {
  MATCH (m:Meter)-[:METERS]->(b)
  WHERE m.kind = 'chilledwater' AND m.branch IS NULL
  RETURN m.id ORDER BY m.id LIMIT 2
} AS meters, COLLECT {
  MATCH (b)-[:LOCATED_AT]->(site:Site)
  RETURN site.tz LIMIT 1
} AS tz
WHERE size(meters) = 1
WITH ets, b, meters[0] AS chw_meter, head(tz) AS tz,
  head([p IN points WHERE p.brick_class IN ['Chilled_Water_Supply_Temperature_Sensor', 'Leaving_Chilled_Water_Temperature_Sensor'] | p.stream_id]) AS chws_temp,
  head([p IN points WHERE p.brick_class IN ['Chilled_Water_Return_Temperature_Sensor', 'Entering_Chilled_Water_Temperature_Sensor'] | p.stream_id]) AS chwr_temp,
  head([p IN points WHERE p.brick_class IN ['Chilled_Water_Flow_Sensor', 'Water_Flow_Sensor'] | p.stream_id]) AS chw_flow
WHERE chws_temp IS NOT NULL AND chwr_temp IS NOT NULL AND chw_flow IS NOT NULL
RETURN ets.id AS equipment,
       {chws_temp: chws_temp, chwr_temp: chwr_temp, chw_flow: chw_flow, chw_meter: chw_meter} AS roles,
       {building: b.id, tz: tz} AS params
ORDER BY equipment
LIMIT 1000
