// ---
// id: zone_too_cold
// title: Bind the zone overcooling rule (zone colder than its lower setpoint while served)
// description: >
//   One row per zone that has an air-temperature sensor and a setpoint property, and whose
//   serving unit (an AHU through a VAV box, or an FCU directly) exposes a supply-fan status.
//   The serving unit is found by walking FEEDS and SERVES upstream at most two hops. The
//   lower setpoint is heating_setpoint_c when the zone has one, otherwise setpoint_c.
// phrase: too cold
// safety_floor: true
// params:
//   equipment: List of zone ids to bind, or null for every zone.
// returns:
//   equipment: Zone id.
//   roles: Role to Point.stream_id; occ is null when the serving unit has no occupancy status.
//   params: setpoint_c and heating_setpoint_c from the zone node, and the serving unit id.
// ---
MATCH (z:Zone)
WHERE ($equipment IS NULL OR z.id IN $equipment)
  AND coalesce(z.heating_setpoint_c, z.setpoint_c) IS NOT NULL
WITH z, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(z)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
    AND p.brick_class IN ['Zone_Air_Temperature_Sensor', 'Air_Temperature_Sensor']
  RETURN p.stream_id ORDER BY p.id
} AS temps, COLLECT {
  MATCH (z) (()<-[:FEEDS|SERVES]-()){1,2} (unit)
  WHERE unit:AHU OR unit:FCU
  RETURN unit ORDER BY unit.id
} AS units
WITH z, head(temps) AS zone_temp, head(units) AS unit
WHERE zone_temp IS NOT NULL AND unit IS NOT NULL
WITH z, zone_temp, unit, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(unit)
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
WITH z, zone_temp, unit,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status'] AND p.part IN ['', 'Supply_Fan'] | p.stream_id]) AS fan,
  head([p IN points WHERE p.brick_class = 'Occupancy_Status' | p.stream_id]) AS occ
WHERE fan IS NOT NULL
RETURN z.id AS equipment,
       {zone_temp: zone_temp, fan: fan, occ: occ} AS roles,
       {setpoint_c: z.setpoint_c, heating_setpoint_c: z.heating_setpoint_c, served_by: unit.id} AS params
ORDER BY equipment
LIMIT 5000
