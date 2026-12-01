// ---
// id: mau_reduction_lost
// title: Bind the fresh-air unit reduction rule (speed no longer reduced in its reduced hours)
// description: >
//   One row per make-up air unit with a supply-fan speed command. The rule learns, from the
//   unit's development period, the hours of the day it ran at its lowest speed, and judges
//   only those hours after it. The site's time zone comes from a zone the unit serves; the
//   chilled-water meter on the unit's branch (metering it, or naming it as its branch) is named
//   so a finding can carry an estimate.
// phrase: at full speed in reduced hours
// safety_floor: false
// params:
//   equipment: List of MAU ids to bind, or null for every MAU.
// returns:
//   equipment: MAU id.
//   roles: fan_speed.
//   params: tz and meter.
// ---
MATCH (u:MAU)
WHERE $equipment IS NULL OR u.id IN $equipment
WITH u,
  COLLECT {
    MATCH (p:Point)-[:POINT_OF]->(u)
    WHERE p.stream_id IS NOT NULL AND coalesce(p.quality, 'ok') <> 'unreliable'
      AND p.brick_class IN ['Fan_Speed_Command', 'Speed_Setpoint', 'Frequency_Command']
      AND coalesce(p.part_class, 'Supply_Fan') IN ['Supply_Fan', 'Fan', 'Discharge_Fan']
    RETURN p.stream_id ORDER BY p.id LIMIT 1
  } AS speeds,
  COLLECT {
    MATCH (u)-[:SERVES]->(:Zone)<-[:HAS_ZONE]-(:Floor)<-[:HAS_FLOOR]-(:Building)-[:LOCATED_AT]->(site:Site)
    RETURN site.tz LIMIT 1
  } AS zones,
  COLLECT {
    MATCH (m:Meter)-[:METERS]->(x)
    WHERE m.kind = 'chilledwater' AND m.stream_id IS NOT NULL AND (x = u OR m.branch = u.id)
    RETURN m.stream_id ORDER BY m.id LIMIT 1
  } AS meters
WHERE size(speeds) > 0
RETURN u.id AS equipment,
       {fan_speed: head(speeds)} AS roles,
       {tz: head(zones), meter: head(meters)} AS params
ORDER BY equipment
LIMIT 1000
