// Barid graph type: the Brick-aligned topology contract, enforced on every write.
//
// * Every label's `id` is declared `IS KEY` (unique and present). This file is the single
//   source of truth for keys: Relate's `ALTER CURRENT GRAPH TYPE SET` replaces standalone
//   constraints, and a standalone UNIQUE on a label keyed here raises ConstraintConflict.
// * Graph types are open-world: undeclared labels, types and properties are still allowed.
//   What is declared is enforced: property types, NOT NULL, and relationship endpoints.
// * Relate allows one endpoint pair per relationship type, so each physical hop has its own
//   type. Multi-endpoint types (CHW_SUPPLIES, SERVES, POINT_OF, METERS, ON, ABOUT, ...) are
//   left undeclared here and checked by queries/checks/ in CI instead.

ALTER CURRENT GRAPH TYPE SET {
  (site:Site => {id :: STRING IS KEY, name :: STRING, tz :: STRING}),
  (bldg:Building => {id :: STRING IS KEY, name :: STRING, use_type :: STRING, floor_area_m2 :: FLOAT}),
  (fl:Floor => {id :: STRING IS KEY, level :: INTEGER}),
  (zone:Zone => {id :: STRING IS KEY, setpoint_c :: FLOAT}),
  (room:Room => {id :: STRING IS KEY, area_m2 :: FLOAT, capacity :: INTEGER}),
  (station:WeatherStation => {id :: STRING IS KEY}),
  (plant:CoolingPlant => {id :: STRING IS KEY, capacity_tr :: FLOAT}),
  (ets:ETS => {id :: STRING IS KEY, contracted_tr :: FLOAT}),
  (chiller:Chiller => {id :: STRING IS KEY, capacity_kw :: FLOAT}),
  (tes:ThermalStorage => {id :: STRING IS KEY, capacity_tr_h :: FLOAT}),
  (ahu:AHU => {id :: STRING IS KEY}),
  (vav:VAV => {id :: STRING IS KEY}),
  (fcu:FCU => {id :: STRING IS KEY}),
  (point:Point => {id :: STRING IS KEY}),
  (meter:Meter => {id :: STRING IS KEY, kind :: STRING NOT NULL, unit :: STRING NOT NULL}),
  (course:Course => {id :: STRING IS KEY}),
  (event:Event => {id :: STRING IS KEY, kind :: STRING NOT NULL}),
  (day:DayProfile => {id :: STRING IS KEY, day :: DATE NOT NULL, kwh :: FLOAT, shape :: VECTOR<FLOAT32>(24) NOT NULL}),
  (rule:Rule => {id :: STRING IS KEY, title :: STRING NOT NULL}),
  (fault:Fault => {id :: STRING IS KEY, severity :: FLOAT, status :: STRING NOT NULL}),
  (judgment:Judgment => {id :: STRING IS KEY, model :: STRING NOT NULL, claim :: STRING NOT NULL}),
  (qrun:QueryRun => {id :: STRING IS KEY, query_id :: STRING NOT NULL}),
  (intervention:Intervention => {id :: STRING IS KEY, action :: STRING NOT NULL, status :: STRING NOT NULL, start :: DATE}),
  (outcome:Outcome => {id :: STRING IS KEY, saved_kwh :: FLOAT NOT NULL}),
  (client:Client => {id :: STRING IS KEY}),
  (fround:FedRound => {id :: STRING IS KEY, round :: INTEGER NOT NULL}),
  (model:ModelVersion => {id :: STRING IS KEY}),
  // Operating hours by day type, as minutes after midnight; `precedence` resolves a date's day type.
  (sched:OperatingSchedule => {id :: STRING IS KEY, name :: STRING NOT NULL, building :: STRING NOT NULL,
    precedence :: LIST<STRING NOT NULL> NOT NULL,
    closed_start_min :: LIST<INTEGER NOT NULL> NOT NULL, closed_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    saturday_start_min :: LIST<INTEGER NOT NULL> NOT NULL, saturday_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    ramadan_start_min :: LIST<INTEGER NOT NULL> NOT NULL, ramadan_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    term_start_min :: LIST<INTEGER NOT NULL> NOT NULL, term_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    break_start_min :: LIST<INTEGER NOT NULL> NOT NULL, break_end_min :: LIST<INTEGER NOT NULL> NOT NULL}),
  // Provenance of a packaged store, written by the store registry just before packaging.
  (bundle:Bundle => {id :: STRING IS KEY, title :: STRING NOT NULL, licence :: STRING NOT NULL,
    sources :: LIST<STRING NOT NULL> NOT NULL, schema_version :: STRING NOT NULL}),
  // Imported Brick entities with no Barid-specific label keep their Brick category.
  (equipment:Equipment => {id :: STRING IS KEY}),
  (location:Location => {id :: STRING IS KEY}),
  (collection:Collection => {id :: STRING IS KEY}),
  (entity:Entity => {id :: STRING IS KEY}),

  (bldg)-[:LOCATED_AT]->(site),
  (site)-[:NEAREST_STATION]->(station),
  (bldg)-[:HAS_FLOOR]->(fl),
  (fl)-[:HAS_ZONE]->(zone),
  (zone)-[:HAS_ROOM]->(room),
  (plant)-[:SUPPLIES_ETS]->(ets),
  (ets)-[:SERVES_BUILDING]->(bldg),
  (tes)-[:BUFFERS]->(plant),
  (ahu)-[:FEEDS]->(vav),
  (meter)-[:HAS_DAY]->(day),
  (bldg)-[:HAS_OPERATING_SCHEDULE]->(sched),
  (course)-[:SCHEDULED_IN => {dow :: INTEGER NOT NULL, start_min :: INTEGER NOT NULL, end_min :: INTEGER NOT NULL}]->(room),
  (event)-[:AFFECTS]->(site),
  (fault)-[:DETECTED_BY]->(rule),
  (judgment)-[:EVIDENCED_BY]->(qrun),
  (judgment)-[:RECOMMENDS]->(intervention),
  (intervention)-[:VERIFIED_BY]->(outcome),
  (fround)-[:INCLUDED]->(client),
  (model)-[:TRAINED_IN]->(fround),
  (model)-[:DERIVED_FROM]->(model),
  (client)-[:USES_MODEL]->(model),
  (client)-[:SIMILAR_TO => {score :: FLOAT NOT NULL}]->(client)
}
