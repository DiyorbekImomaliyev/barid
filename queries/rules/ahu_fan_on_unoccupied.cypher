// ---
// id: ahu_fan_on_unoccupied
// title: Bind the unoccupied-fan rule (supply fan running while the system is unoccupied)
// description: >
//   One row per AHU that exposes both a supply-fan status and an occupancy status from its
//   own controller. Buildings without an occupancy point are judged by the calendar rules
//   (ahu_cooling_on_weekend, ahu_cooling_ramadan_offhours) instead. Unreliable points are
//   never bound.
// phrase: running after hours
// safety_floor: false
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
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ
WHERE fan IS NOT NULL AND occ IS NOT NULL
RETURN ahu.id AS equipment, {fan: fan, occ: occ} AS roles, {} AS params
ORDER BY equipment
LIMIT 1000
