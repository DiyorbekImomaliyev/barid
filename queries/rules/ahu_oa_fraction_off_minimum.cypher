// ---
// id: ahu_oa_fraction_off_minimum
// title: Bind APAR R2/R18 (outdoor-air fraction far from its design minimum)
// description: >
//   One row per AHU that exposes mixed, return and outdoor air temperatures, cooling-valve
//   and outdoor-air damper commands and a supply-fan status. The design minimum outdoor-air
//   fraction and minimum damper position are read from the AHU node when it carries them.
//   Unreliable points are never bound.
// phrase: outdoor air far from its minimum
// safety_floor: false
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id; optional roles are null when the AHU lacks the point.
//   params: min_oa_fraction and min_oa_damper from the AHU node (null when absent).
// ---
MATCH (ahu:AHU)
WHERE $equipment IS NULL OR ahu.id IN $equipment
WITH ahu, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ahu)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class, part: CASE
    WHEN p.part_class = 'Fan' AND EXISTS {
      MATCH (f:Equipment {id: p.part}) (()-[:SUPPLIES|SERVES]->()){1,3} (t)
      WHERE t:VAV OR t:FCU OR t:Zone OR t:Room
    } THEN 'Supply_Fan'
    WHEN p.part_class = 'Discharge_Fan' THEN 'Supply_Fan'
    WHEN p.part_class IN ['Chilled_Water_Valve', 'Cooling_Valve'] THEN 'Cooling_Coil'
    WHEN p.part_class IN ['Hot_Water_Valve', 'Heating_Valve'] THEN 'Heating_Coil'
    ELSE coalesce(p.part_class, '') END}
} AS points
WITH ahu,
  head([p IN points WHERE p.brick_class = 'Mixed_Air_Temperature_Sensor' | p.stream_id]) AS mat,
  head([p IN points WHERE p.brick_class = 'Return_Air_Temperature_Sensor' | p.stream_id]) AS rat,
  head([p IN points WHERE p.brick_class = 'Outside_Air_Temperature_Sensor' | p.stream_id]) AS oat,
  coalesce(head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]),
    head([p IN points WHERE p.brick_class = 'Cooling_Command' AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id])) AS ccv_cmd,
  head([p IN points WHERE p.brick_class = 'Damper_Position_Command' AND p.part IN ['', 'Outside_Damper'] | p.stream_id]) AS oad_cmd,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ,
  head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['Hot_Water_Coil', 'Heating_Coil'] | p.stream_id]) AS hcv_cmd
WHERE mat IS NOT NULL AND rat IS NOT NULL AND oat IS NOT NULL AND ccv_cmd IS NOT NULL
  AND oad_cmd IS NOT NULL AND fan IS NOT NULL
RETURN ahu.id AS equipment,
       {mat: mat, rat: rat, oat: oat, ccv_cmd: ccv_cmd, oad_cmd: oad_cmd, fan: fan, occ: occ, hcv_cmd: hcv_cmd} AS roles,
       {min_oa_fraction: ahu.min_oa_fraction, min_oa_damper: ahu.min_oa_damper} AS params
ORDER BY equipment
LIMIT 1000
