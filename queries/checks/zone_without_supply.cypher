// ---
// id: check_zone_without_supply
// title: Every zone is reachable from a cooling source
// description: >
//   Each HVAC zone must be served by a VAV or FCU that traces back to a chilled-water
//   source (Chiller or ETS). An orphan zone cannot be diagnosed or attributed to a meter.
//   Returns violations; zero rows means pass.
// ---
MATCH (z:Zone)
WHERE NOT EXISTS {
  MATCH (src)-[:CHW_SUPPLIES]->(unit)
  WHERE (src:Chiller OR src:ETS)
    AND ((unit:FCU AND (unit)-[:SERVES]->(z)) OR (unit:AHU AND (unit)-[:FEEDS]->(:VAV)-[:SERVES]->(z)))
}
RETURN z.id AS zone
LIMIT 100
