// ---
// id: ahu_simultaneous_heating_cooling
// title: Bind the simultaneous heating and cooling rule (both coil valves open while running)
// description: >
//   One row per AHU with a heating valve command, a cooling valve command and a supply-fan
//   status. A unit the graph marks reheat_by_design (a dehumidifying unit) is passed that flag
//   and not judged; one that is not marked but heated and cooled together through its
//   development period is treated the same way by the rule. The unit's chilled-water meter is
//   named so a finding can carry an estimate.
// phrase: heating and cooling at once
// safety_floor: false
// params:
//   equipment: List of AHU ids to bind, or null for every AHU.
// returns:
//   equipment: AHU id.
//   roles: hcv_cmd, ccv_cmd and fan.
//   params: reheat_by_design (null when the graph does not say) and meter.
// ---
MATCH (a:AHU)
WHERE $equipment IS NULL OR a.id IN $equipment
WITH a, COLLECT {
  MATCH (p:Point)-[:POINT_OF]->(a)
  WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
  RETURN p {.stream_id, .brick_class, part: coalesce(p.part_class, '')} ORDER BY p.id LIMIT 200
} AS points
WITH a,
  head([p IN points WHERE p.brick_class = 'Valve_Position_Command'
        AND p.part IN ['Hot_Water_Coil', 'Heating_Coil', 'Hot_Water_Valve', 'Heating_Valve'] | p.stream_id]) AS hcv,
  head([p IN points WHERE p.brick_class = 'Valve_Position_Command'
        AND p.part IN ['Chilled_Water_Coil', 'Cooling_Coil', 'Chilled_Water_Valve', 'Cooling_Valve'] | p.stream_id]) AS ccv,
  head([p IN points WHERE p.brick_class IN ['Fan_On_Off_Status', 'Fan_Status', 'On_Off_Status', 'Run_Status']
        AND p.part IN ['', 'Supply_Fan', 'Fan', 'Discharge_Fan'] | p.stream_id]) AS fan
WHERE hcv IS NOT NULL AND ccv IS NOT NULL AND fan IS NOT NULL
WITH a, hcv, ccv, fan, COLLECT {
  MATCH (m:Meter)-[:METERS]->(a)
  WHERE m.kind = 'chilledwater' AND m.stream_id IS NOT NULL
  RETURN m.stream_id ORDER BY m.id LIMIT 1
} AS meters
RETURN a.id AS equipment,
       {hcv_cmd: hcv, ccv_cmd: ccv, fan: fan} AS roles,
       {reheat_by_design: a.reheat_by_design, meter: head(meters)} AS params
ORDER BY equipment
LIMIT 1000
