// ---
// id: ahu_oa_damper_feedback_mismatch
// title: Bind the damper feedback rule (outdoor-air damper position does not follow its command)
// description: >
//   One row per AHU whose outdoor-air damper exposes both a position command and a position
//   sensor, plus a supply-fan status. AHUs without damper feedback do not bind this rule;
//   APAR R2/R18 and R10 still judge the damper from temperatures. Unreliable points are
//   never bound.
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
  RETURN p {.stream_id, .brick_class, part: coalesce(p.part_class, '')}
} AS points
WITH ahu,
  head([p IN points WHERE p.brick_class = 'Damper_Position_Command' AND p.part IN ['', 'Outside_Damper'] | p.stream_id]) AS oad_cmd,
  head([p IN points WHERE p.brick_class = 'Damper_Position_Sensor' AND p.part IN ['', 'Outside_Damper'] | p.stream_id]) AS oad_pos,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ
WHERE oad_cmd IS NOT NULL AND oad_pos IS NOT NULL AND fan IS NOT NULL
RETURN ahu.id AS equipment, {oad_cmd: oad_cmd, oad_pos: oad_pos, fan: fan, occ: occ} AS roles, {} AS params
ORDER BY equipment
LIMIT 1000
