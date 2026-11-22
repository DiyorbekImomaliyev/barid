// ---
// id: ahu_fan_on_unoccupied
// title: Bind the unoccupied-fan rule (supply fan running while the system is unoccupied)
// description: >
//   One row per AHU that exposes both a supply-fan status and an occupancy status from its
//   own controller. Buildings without an occupancy point are judged by the calendar rules
//   (ahu_cooling_on_weekend, ahu_cooling_ramadan_offhours) instead. Unreliable points are
//   never bound.
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: Role to Point.stream_id.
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
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ
WHERE fan IS NOT NULL AND occ IS NOT NULL
RETURN ahu.id AS equipment, {fan: fan, occ: occ} AS roles, {} AS params
ORDER BY equipment
LIMIT 1000
