// ---
// id: check_building_without_cooling_source
// title: Every building is served by an energy transfer station or a chiller
// description: >
//   Chilled water reaches a building either through a district-cooling ETS (SERVES_BUILDING)
//   or from a chiller that supplies a unit serving one of its zones. A building with
//   neither cannot be traced from a plant fault to the spaces it affects. Returns
//   violations; zero rows means pass.
// ---
MATCH (b:Building)
WHERE NOT EXISTS { MATCH (:ETS)-[:SERVES_BUILDING]->(b) }
  AND NOT EXISTS {
    MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone) (()<-[:FEEDS|SERVES]-()){1,2} (unit)<-[:CHW_SUPPLIES]-(:Chiller)
  }
RETURN b.id AS building
LIMIT 100
