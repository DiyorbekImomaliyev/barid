// ---
// id: ahu_cooling_valve_not_closing
// title: Bind the valve-leak feedback rule (cooling valve open although commanded closed)
// description: >
//   One row per AHU whose cooling coil exposes both a valve command and a valve position
//   sensor, plus a supply-fan status. Many controllers do not wire position feedback, and
//   such AHUs simply do not bind this rule. Unreliable points are never bound.
// phrase: cooling valve leaking when closed
// safety_floor: false
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id; occ is null when the AHU has no occupancy status.
//   params: Empty map (the rule needs no design values).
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
  head([p IN points WHERE p.brick_class IN ['Valve_Position_Command', 'Valve_Command'] AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]) AS ccv_cmd,
  head([p IN points WHERE p.brick_class = 'Valve_Position_Sensor' AND p.part IN ['', 'Chilled_Water_Coil', 'Cooling_Coil'] | p.stream_id]) AS ccv_pos,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ
WHERE ccv_cmd IS NOT NULL AND ccv_pos IS NOT NULL AND fan IS NOT NULL
RETURN ahu.id AS equipment, {ccv_cmd: ccv_cmd, ccv_pos: ccv_pos, fan: fan, occ: occ} AS roles, {} AS params
ORDER BY equipment
LIMIT 1000
