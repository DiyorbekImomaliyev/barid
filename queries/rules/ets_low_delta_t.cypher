// ---
// id: ets_low_delta_t
// title: Bind the district-cooling low delta-T rule at each energy transfer station
// description: >
//   One row per ETS that exposes chilled-water supply and return temperatures; a
//   chilled-water flow sensor is optional and, when present, keeps no-load periods out of
//   the judgement. The design delta-T is read from the ETS node when it carries one.
//   Unreliable points are never bound.
// phrase: chilled-water delta-T too low
// safety_floor: false
// params:
//   equipment: List of ETS ids to bind, or null for every ETS.
// returns:
//   equipment: ETS id.
//   roles: Role to Point.stream_id; chw_flow is null when the ETS has no flow sensor.
//   params: design_delta_t (degC) from the ETS node, or null.
// ---
MATCH (ets:ETS)
WHERE $equipment IS NULL OR ets.id IN $equipment
WITH ets, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ets)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class}
} AS points
WITH ets,
  head([p IN points WHERE p.brick_class IN ['Chilled_Water_Supply_Temperature_Sensor', 'Leaving_Chilled_Water_Temperature_Sensor'] | p.stream_id]) AS chws_temp,
  head([p IN points WHERE p.brick_class IN ['Chilled_Water_Return_Temperature_Sensor', 'Entering_Chilled_Water_Temperature_Sensor'] | p.stream_id]) AS chwr_temp,
  head([p IN points WHERE p.brick_class IN ['Chilled_Water_Flow_Sensor', 'Water_Flow_Sensor'] | p.stream_id]) AS chw_flow
WHERE chws_temp IS NOT NULL AND chwr_temp IS NOT NULL
RETURN ets.id AS equipment,
       {chws_temp: chws_temp, chwr_temp: chwr_temp, chw_flow: chw_flow} AS roles,
       {design_delta_t: coalesce(ets.design_delta_t_c, ets.design_delta_t)} AS params
ORDER BY equipment
LIMIT 1000
