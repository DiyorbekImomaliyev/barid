// ---
// id: ahu_sat_below_mat_valve_closed
// title: Bind APAR R1/R7 low side (supply air colder than mixed air, cooling valve closed)
// description: >
//   One row per AHU that exposes supply-air and mixed-air temperatures, a cooling-valve
//   command and a supply-fan status. Occupancy, outdoor-air damper and heating-valve points
//   are optional and only refine the operating mode. Unreliable points are never bound.
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id; optional roles are null when the AHU lacks the point.
//   params: Design values read from the AHU node (null when absent).
// ---
MATCH (ahu:AHU)
WHERE $equipment IS NULL OR ahu.id IN $equipment
WITH ahu, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ahu)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class, part: coalesce(p.part_class, '')}
} AS points
WITH ahu,
  head([p IN points WHERE p.brick_class IN ['Supply_Air_Temperature_Sensor', 'Discharge_Air_Temperature_Sensor'] | p.stream_id]) AS sat,
  head([p IN points WHERE p.brick_class = 'Mixed_Air_Temperature_Sensor' | p.stream_id]) AS mat,
  head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]) AS ccv_cmd,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ,
  head([p IN points WHERE p.brick_class = 'Damper_Position_Command' AND p.part IN ['', 'Outside_Damper'] | p.stream_id]) AS oad_cmd,
  head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['Hot_Water_Coil', 'Heating_Coil'] | p.stream_id]) AS hcv_cmd
WHERE sat IS NOT NULL AND mat IS NOT NULL AND ccv_cmd IS NOT NULL AND fan IS NOT NULL
RETURN ahu.id AS equipment,
       {sat: sat, mat: mat, ccv_cmd: ccv_cmd, fan: fan, occ: occ, oad_cmd: oad_cmd, hcv_cmd: hcv_cmd} AS roles,
       {min_oa_damper: ahu.min_oa_damper} AS params
ORDER BY equipment
LIMIT 1000
