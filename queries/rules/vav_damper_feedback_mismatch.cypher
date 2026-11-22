// ---
// id: vav_damper_feedback_mismatch
// title: Bind the terminal-damper feedback rule (VAV damper position does not follow its command)
// description: >
//   One row per VAV box that exposes a damper position command and a damper position
//   sensor, fed by an AHU (or itself carrying) a supply-fan status, so the damper is only
//   judged while air is moving. Unreliable points are never bound.
// params:
//   equipment: List of VAV ids to bind, or null for every VAV box.
// returns:
//   equipment: VAV id.
//   roles: Role to Point.stream_id; occ is null when the AHU has no occupancy status.
//   params: The id of the feeding AHU.
// ---
MATCH (vav:VAV)
WHERE $equipment IS NULL OR vav.id IN $equipment
OPTIONAL MATCH (ahu:AHU)-[:FEEDS]->(vav)
WITH vav, ahu, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(vav)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class}
} AS own, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(ahu)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class, part: coalesce(p.part_class, '')}
} AS upstream
WITH vav, ahu,
  head([p IN own WHERE p.brick_class = 'Damper_Position_Command' | p.stream_id]) AS damper_cmd,
  head([p IN own WHERE p.brick_class = 'Damper_Position_Sensor' | p.stream_id]) AS damper_pos,
  head([p IN upstream WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN upstream WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ
WHERE damper_cmd IS NOT NULL AND damper_pos IS NOT NULL AND fan IS NOT NULL
RETURN vav.id AS equipment,
       {damper_cmd: damper_cmd, damper_pos: damper_pos, fan: fan, occ: occ} AS roles,
       {fed_by: ahu.id} AS params
ORDER BY equipment
LIMIT 5000
