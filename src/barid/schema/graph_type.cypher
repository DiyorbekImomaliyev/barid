// Barid graph type 2.1.0: campus and hotel in one Brick-aligned contract, enforced on every write.
//
// * Every label's `id` is declared `IS KEY` (unique and present). This file is the single
//   source of truth for keys: Relate's `ALTER CURRENT GRAPH TYPE SET` replaces standalone
//   constraints, and a standalone UNIQUE on a label keyed here raises ConstraintConflict.
// * Graph types are open-world: undeclared labels, types and properties are still allowed.
//   What is declared is enforced: property types, NOT NULL, and relationship endpoints.
// * Relate allows one endpoint pair per relationship type, so each physical hop has its own
//   type. Types with several pairs (CHW_SUPPLIES, SERVES, POINT_OF, METERS, ON, ABOUT,
//   SUPERSEDES, RECORDS, ...) are left undeclared here; queries/checks/undeclared_endpoints
//   states their allowed pairs and CI enforces them.
// * A second label is written explicitly: a guest room is `:GuestRoom:Room`, a fault is
//   `:Fault:Finding`. A declared endpoint matches a node's second label, so HAS_ROOM accepts
//   a guest room and RAISED_FOR accepts every kind of finding. Implied labels stay out of
//   this file (a preview feature); checks/guest_room_is_room and checks/finding_has_label
//   prove the second label on every store.
// * `Addressable` is the shared lookup label: every node with an id carries it but the bundle
//   and the search entries, which describe the twin rather than belong to it. Its key makes an
//   id unique across labels and backs the id lookup. Every node also states its most specific
//   label in `primary_label` (barid.schema.labels).
// * Event times are ZONED DATETIME (named zone Asia/Qatar); calendar days are DATE.
// * DETECTED_BY is declared on Finding: every kind of finding (a fault, a data gap) is written
//   with its kind's label and `Finding` (checks/finding_has_label holds writers to it).
// * One tightening waits for every writer to meet it: Building.use_type is set by every store
//   builder and becomes NOT NULL once the Brick import maps a building use too.

ALTER CURRENT GRAPH TYPE SET {
  (addressable:Addressable => {id :: STRING IS KEY}),

  // Place
  (site:Site => {id :: STRING IS KEY, name :: STRING, tz :: STRING}),
  (bldg:Building => {id :: STRING IS KEY, name :: STRING, use_type :: STRING, floor_area_m2 :: FLOAT,
    keys :: INTEGER, stars :: INTEGER}),
  (fl:Floor => {id :: STRING IS KEY, level :: INTEGER}),
  (zone:Zone => {id :: STRING IS KEY, setpoint_c :: FLOAT}),
  (room:Room => {id :: STRING IS KEY, area_m2 :: FLOAT, capacity :: INTEGER}),
  // A hotel guest room is also a Room, whose key it shares; it has no key of its own.
  // stays_from to stays_until are the nights its stays are known for: inside them a night with no
  // stay is vacant, outside them nothing is known.
  (guest:GuestRoom => {number :: STRING NOT NULL, room_type :: STRING, has_balcony :: BOOLEAN,
    stays_from :: DATE, stays_until :: DATE}),
  (station:WeatherStation => {id :: STRING IS KEY}),

  // Plant, equipment and telemetry. Stream health lives on the stream node (Point, Meter).
  (plant:CoolingPlant => {id :: STRING IS KEY, capacity_tr :: FLOAT}),
  (ets:ETS => {id :: STRING IS KEY, contracted_tr :: FLOAT}),
  (chiller:Chiller => {id :: STRING IS KEY, capacity_kw :: FLOAT}),
  (tes:ThermalStorage => {id :: STRING IS KEY, capacity_tr_h :: FLOAT}),
  (ahu:AHU => {id :: STRING IS KEY}),
  (vav:VAV => {id :: STRING IS KEY}),
  (fcu:FCU => {id :: STRING IS KEY}),
  (mau:MAU => {id :: STRING IS KEY, serves_role :: STRING}),
  (point:Point => {id :: STRING IS KEY, health :: STRING, health_since :: ZONED DATETIME,
    last_ts :: ZONED DATETIME, late_count :: INTEGER, reject_count :: INTEGER}),
  (meter:Meter => {id :: STRING IS KEY, kind :: STRING NOT NULL, unit :: STRING NOT NULL,
    health :: STRING, health_since :: ZONED DATETIME, last_ts :: ZONED DATETIME,
    late_count :: INTEGER, reject_count :: INTEGER}),

  // Use and calendar
  (course:Course => {id :: STRING IS KEY}),
  (event:Event => {id :: STRING IS KEY, kind :: STRING NOT NULL, attendance :: INTEGER}),
  // A hotel room night as the PMS states it: room state and a guest count, never a guest's identity.
  (stay:RoomStay => {id :: STRING IS KEY, status :: STRING NOT NULL, arrive :: DATE NOT NULL,
    depart :: DATE NOT NULL, guests :: INTEGER}),
  (day:DayProfile => {id :: STRING IS KEY, day :: DATE NOT NULL, kwh :: FLOAT, shape :: VECTOR<FLOAT32>(24) NOT NULL}),
  // Operating hours by day type, as minutes after midnight; `precedence` resolves a date's day type.
  (sched:OperatingSchedule => {id :: STRING IS KEY, name :: STRING NOT NULL, building :: STRING NOT NULL,
    precedence :: LIST<STRING NOT NULL> NOT NULL,
    closed_start_min :: LIST<INTEGER NOT NULL> NOT NULL, closed_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    saturday_start_min :: LIST<INTEGER NOT NULL> NOT NULL, saturday_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    ramadan_start_min :: LIST<INTEGER NOT NULL> NOT NULL, ramadan_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    term_start_min :: LIST<INTEGER NOT NULL> NOT NULL, term_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    break_start_min :: LIST<INTEGER NOT NULL> NOT NULL, break_end_min :: LIST<INTEGER NOT NULL> NOT NULL,
    setback :: LIST<STRING NOT NULL>}),

  // Findings: every kind also carries Finding, and every finding is DETECTED_BY a rule.
  // A safety-floor rule's findings may be ranked lower by feedback, never suppressed.
  // A rule's repairs follow its causes, most likely first; {place} stands for the card's place.
  (rule:Rule => {id :: STRING IS KEY, title :: STRING NOT NULL, safety_floor :: BOOLEAN, phrase :: STRING,
    repairs :: LIST<STRING NOT NULL>}),
  (finding:Finding => {id :: STRING IS KEY, status :: STRING NOT NULL}),
  (fault:Fault => {id :: STRING IS KEY, severity :: FLOAT, status :: STRING NOT NULL,
    unscheduled_cooling_kwh :: FLOAT, unscheduled_cooling_hours :: INTEGER,
    unscheduled_cooling_meter :: STRING, unscheduled_cooling_share :: FLOAT,
    fan_coil_cooling_kwh :: FLOAT, fan_coil_hours :: FLOAT, fan_coil :: STRING, fan_coil_capacity_kw :: FLOAT,
    fan_coil_avoidable_kwh :: FLOAT, fan_coil_avoidable_low_kwh :: FLOAT, fan_coil_avoidable_high_kwh :: FLOAT,
    fan_coil_spells :: INTEGER, fan_coil_spells_compared :: INTEGER, fan_coil_peers :: INTEGER,
    fan_coil_peers_alike :: STRING, fan_coil_calibration :: FLOAT, fan_coil_calibration_meter :: STRING}),
  (anomaly:Anomaly => {id :: STRING IS KEY, day :: DATE NOT NULL, residual_kwh :: FLOAT NOT NULL,
    status :: STRING NOT NULL, band_lo :: FLOAT, band_hi :: FLOAT, cusum :: FLOAT}),
  (gap:DataGap => {id :: STRING IS KEY, status :: STRING NOT NULL, reason :: STRING NOT NULL}),

  // Judgment ledger
  (judgment:Judgment => {id :: STRING IS KEY, model :: STRING NOT NULL, claim :: STRING NOT NULL,
    recommended_action :: STRING}),
  (qrun:QueryRun => {id :: STRING IS KEY, query_id :: STRING NOT NULL}),
  // An intervention is also the work order. The param_* and preview_* fields serve
  // "edit then approve" and stay unused unless it ships.
  (intervention:Intervention => {id :: STRING IS KEY, action :: STRING NOT NULL, status :: STRING NOT NULL,
    start :: DATE, mv_option :: STRING, acts_on :: LIST<STRING NOT NULL>, plan_frozen_at :: ZONED DATETIME,
    mds_kwh :: FLOAT, proposed_by :: STRING,
    param_name :: STRING, param_min :: FLOAT, param_max :: FLOAT, param_grid :: LIST<FLOAT NOT NULL>,
    preview_kwh_grid :: LIST<FLOAT NOT NULL>, preview_worst_zone_c_grid :: LIST<FLOAT NOT NULL>,
    external_id :: STRING, priority :: STRING, assigned_role :: STRING, due_date :: DATE,
    failure_code :: STRING, cause_code :: STRING, actual_hours :: FLOAT, completed_at :: ZONED DATETIME,
    mv_plan :: STRING, mv_plan_digest :: STRING, mv_plan_version :: INTEGER,
    mv_plan_history :: LIST<STRING NOT NULL>, mv_plan_rules :: STRING, mv_window :: STRING,
    mv_model :: STRING, mv_features :: LIST<STRING NOT NULL>, mv_interval_method :: STRING,
    mv_calibration :: STRING}),
  // The property contract is barid.mv.outcome.OUTCOME_CONTRACT; the meter is MEASURED_ON.
  // An intervention's mv_* properties are its M&V plan (barid.mv.plan): fixed at approval,
  // versioned, never tuned afterwards. An outcome names the plan it was measured on, carries
  // the interval calibrated on the twin's no-fix units and the one calibrated on real meters,
  // and repeats the measurement on the whole-building meter beside the meter the fix acts on.
  (outcome:Outcome => {id :: STRING IS KEY, saved_kwh :: FLOAT NOT NULL, option :: STRING,
    interval_method :: STRING, ci_low_cal :: FLOAT, ci_high_cal :: FLOAT, n_calibration :: INTEGER,
    window :: STRING, plan_version :: INTEGER, plan_digest :: STRING,
    calibration_set :: STRING, calibration_report :: STRING, calibration_coverage_pct :: FLOAT,
    ci_low_cal_elec :: FLOAT, ci_high_cal_elec :: FLOAT,
    ci_low_real :: FLOAT, ci_high_real :: FLOAT, real_includes_zero :: BOOLEAN,
    n_real_calibration :: INTEGER, real_calibration_report :: STRING,
    whole_building_meter :: STRING, whole_building_saved_kwh :: FLOAT, whole_building_saved_pct :: FLOAT,
    whole_building_ci_low_cal :: FLOAT, whole_building_ci_high_cal :: FLOAT,
    whole_building_verdict :: STRING, whole_building_verdict_reason :: STRING,
    whole_building_ci_low_real :: FLOAT, whole_building_ci_high_real :: FLOAT,
    whole_building_real_includes_zero :: BOOLEAN}),

  // Inbox, decisions and memory (bi-temporal: valid time and record time; SUPERSEDES corrects)
  // A card's text, place and value are what queries/commands/card_upsert writes. Its text,
  // zones, simulated and value_what/value_basis are always set there and become NOT NULL once
  // every writer of a card sets them. A card that groups guest-room findings (a hotel's, one per
  // cause) also states its rooms; it is RAISED_FOR its finding seen last and COVERS the others.
  (inbox:InboxItem => {id :: STRING IS KEY, state :: STRING NOT NULL, opened_at :: ZONED DATETIME NOT NULL,
    text_source :: STRING NOT NULL, rank :: INTEGER NOT NULL, updated_at :: ZONED DATETIME,
    suppressed_by :: STRING, rank_lowered_by :: STRING, conflict :: BOOLEAN, review_due :: BOOLEAN,
    note_ids :: LIST<STRING NOT NULL>,
    effect_text :: STRING, cost_usd :: FLOAT,
    title :: STRING, place :: STRING, summary :: STRING, recommended_action :: STRING, work_order :: STRING,
    severity_level :: STRING, site :: STRING, building :: STRING, zone :: STRING, unit :: STRING, meter :: STRING,
    zones :: LIST<STRING NOT NULL>, simulated :: BOOLEAN, metered :: BOOLEAN, work_order_shown :: STRING,
    value_what :: STRING, value_basis :: STRING, value_kwh :: FLOAT, value_low :: FLOAT, value_high :: FLOAT,
    value_qar :: FLOAT, value_tco2 :: FLOAT, value_period :: STRING, value_source :: STRING,
    value_note :: STRING, value_query :: STRING, value_day_types :: LIST<STRING NOT NULL>,
    rooms :: INTEGER, rooms_open :: INTEGER, floors :: LIST<STRING NOT NULL>,
    room_names :: LIST<STRING NOT NULL>, shared :: LIST<STRING NOT NULL>}),
  (decision:Decision => {id :: STRING IS KEY, kind :: STRING NOT NULL, role :: STRING NOT NULL,
    at :: ZONED DATETIME NOT NULL, command_id :: STRING NOT NULL, reason :: STRING, reason_code :: STRING,
    work_order :: STRING, param_name :: STRING, param_value :: FLOAT}),
  // A note's provenance is in its links, as an agent-memory fact's: it comes FROM the ledger event
  // that wrote it, is ABOUT a place, SILENCES rules (none: every rule there) and, once closed, is
  // CLOSED_BY the event that closed it. closed_by keeps that command's id so a command statement
  // tells its own replay from another command before the event exists (checks/feedback_provenance).
  (feedback:Feedback => {id :: STRING IS KEY, kind :: STRING NOT NULL, text :: STRING NOT NULL,
    valid_from :: ZONED DATETIME NOT NULL, recorded_at :: ZONED DATETIME NOT NULL,
    by_role :: STRING NOT NULL, scope :: STRING NOT NULL,
    valid_to :: ZONED DATETIME, review_at :: DATE, closed_at :: ZONED DATETIME, closed_reason :: STRING,
    closed_by :: STRING}),
  // The hash chain: hash = SHA-256 of the event's canonical JSON without hash, checked in Python.
  (ledger:LedgerEvent => {id :: STRING IS KEY, seq :: INTEGER NOT NULL, kind :: STRING NOT NULL,
    subject :: STRING NOT NULL, at :: ZONED DATETIME NOT NULL, payload_json :: STRING NOT NULL,
    prev_hash :: STRING NOT NULL, hash :: STRING NOT NULL}),
  // The twin's what-if of a card's fix, written before anyone decides (barid.live.whatif): the
  // twin with and without the fix over a stated window. Always simulated, never an Outcome; it
  // PREVIEWS the card or work order it informs, as known on its as_of date.
  (preview:TwinPreview => {id :: STRING IS KEY, target :: STRING NOT NULL, title :: STRING NOT NULL,
    simulated :: BOOLEAN NOT NULL, method :: STRING NOT NULL, as_of :: DATE NOT NULL,
    window_start :: DATE NOT NULL, window_end :: DATE NOT NULL, remedy :: STRING NOT NULL,
    verdict :: STRING NOT NULL, reason :: STRING NOT NULL, digest :: STRING NOT NULL,
    kwh :: FLOAT, kwh_low :: FLOAT, kwh_high :: FLOAT, kwh_th :: FLOAT, building_kwh :: FLOAT,
    comfort_hours_before :: INTEGER, comfort_hours_after :: INTEGER, humid_hours_before :: INTEGER,
    humid_hours_after :: INTEGER, in_force :: LIST<STRING NOT NULL>, refused_zones :: LIST<STRING NOT NULL>}),

  // Live operations: one per site; the UI shows commit lag from it.
  (live:LiveState => {id :: STRING IS KEY, watermark :: ZONED DATETIME, committed_at :: ZONED DATETIME,
    readings :: INTEGER, rejects :: INTEGER, late :: INTEGER}),
  // A notice of a card that needs a person, one per card and channel (barid.live.notices): who was
  // told (the channel and the receiver's origin), what (the JSON sent, word for word), when the
  // twin posted the card (event time) and when the receiver had it (wall time), and how it went.
  (notice:Notice => {id :: STRING IS KEY, channel :: STRING NOT NULL, state :: STRING NOT NULL,
    receiver :: STRING NOT NULL, body_json :: STRING NOT NULL, posted_at :: ZONED DATETIME NOT NULL,
    attempts :: INTEGER NOT NULL, sent_at :: ZONED DATETIME, error :: STRING}),

  // Federation store
  (client:Client => {id :: STRING IS KEY}),
  (fround:FedRound => {id :: STRING IS KEY, round :: INTEGER NOT NULL}),
  (model:ModelVersion => {id :: STRING IS KEY, sigma :: FLOAT, clip :: FLOAT, epsilon :: FLOAT, delta :: FLOAT,
    secagg :: BOOLEAN}),

  // Search (barid.agent.search): one entry DESCRIBES each searchable node, with the words
  // full-text search reads and their hashed embedding. Written from the graph with it.
  (search:SearchEntry => {id :: STRING IS KEY, kind :: STRING NOT NULL, title :: STRING NOT NULL,
    text :: STRING NOT NULL, embedding :: VECTOR<FLOAT32>(384) NOT NULL}),

  // Provenance of a packaged store, written by the store registry just before packaging.
  (bundle:Bundle => {id :: STRING IS KEY, title :: STRING NOT NULL, licence :: STRING NOT NULL,
    sources :: LIST<STRING NOT NULL> NOT NULL, schema_version :: STRING NOT NULL,
    fingerprint :: STRING, relate_version :: STRING, ledger_head :: STRING}),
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
  (event)-[:BOOKS]->(room),
  (stay)-[:IN_ROOM]->(room),
  (finding)-[:DETECTED_BY]->(rule),
  (anomaly)-[:ON_METER]->(meter),
  (judgment)-[:EVIDENCED_BY]->(qrun),
  (judgment)-[:RECOMMENDS]->(intervention),
  (intervention)-[:VERIFIED_BY]->(outcome),
  (intervention)-[:BOUNDED_BY]->(meter),
  (outcome)-[:MEASURED_ON]->(meter),
  (inbox)-[:RAISED_FOR]->(finding),
  (inbox)-[:COVERS]->(finding),
  (inbox)-[:EXPLAINED_BY]->(judgment),
  (decision)-[:DECIDES]->(inbox),
  (decision)-[:AUTHORISES]->(intervention),
  (feedback)-[:SILENCES]->(rule),
  (feedback)-[:FROM]->(ledger),
  (feedback)-[:CLOSED_BY]->(ledger),
  (ledger)-[:PREV]->(ledger),
  (live)-[:OF_SITE]->(site),
  (notice)-[:NOTICE_OF]->(inbox),
  (fround)-[:INCLUDED]->(client),
  (model)-[:TRAINED_IN]->(fround),
  (model)-[:DERIVED_FROM]->(model),
  (client)-[:USES_MODEL]->(model),
  (client)-[:SIMILAR_TO => {score :: FLOAT NOT NULL}]->(client),
  (search)-[:DESCRIBES]->(addressable)
}
