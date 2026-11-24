/**
 * Every Cypher statement the explorer runs. Each view's numbers come from one of these,
 * executed by Relate in the browser; the console lists them so nothing on screen is
 * opaque. All are parameterised, bounded (`LIMIT`, `*1..N`) and read-only.
 */

export interface AppQuery {
  id: string;
  title: string;
  description: string;
  statement: string;
  /** Parameter name to a short description; also the console's form fields. */
  params: Record<string, string>;
  /** Values that make the query meaningful on its own in the console. */
  defaults: Record<string, unknown>;
}

const OPEN = "open";
/** Chilled-water and air path, upstream to downstream. */
const SUPPLY = "SUPPLIES_ETS|CHW_SUPPLIES|FEEDS|SERVES|HAS_ROOM";

function query(q: Omit<AppQuery, "params" | "defaults"> & Partial<Pick<AppQuery, "params" | "defaults">>): AppQuery {
  return { params: {}, defaults: {}, ...q, statement: q.statement.trim() };
}

export const Q = {
  overview: query({
    id: "overview_counts",
    title: "Campus at a glance",
    description: "Buildings, zones, rooms, cooling equipment and open faults, counted in one statement.",
    statement: `
RETURN COUNT { MATCH (:Building) } AS buildings,
       COUNT { MATCH (:Zone) } AS zones,
       COUNT { MATCH (:Room) } AS rooms,
       COUNT { MATCH (e) WHERE e:AHU OR e:VAV OR e:FCU OR e:ETS OR e:Chiller } AS equipment,
       COUNT { MATCH (f:Fault) WHERE f.status = $status } AS open_faults`,
    params: { status: "Fault status counted as open" },
    defaults: { status: OPEN },
  }),

  savings: query({
    id: "verified_savings",
    title: "Verified savings",
    description:
      "Outcomes whose interval excludes zero, summed as the electricity they avoid: thermal (kWh_th) and electrical (kWh) savings do not add, their plant-electricity equivalents do.",
    statement: `
MATCH (:Intervention)-[:VERIFIED_BY]->(o:Outcome)
WHERE o.verdict IN $verdicts
RETURN count(o) AS outcomes, count(CASE WHEN o.verdict = 'verified' THEN 1 END) AS compliant,
       sum(o.saved_kwh_elec) AS kwh_elec, sum(o.saved_tco2) AS tco2, sum(o.saved_qar) AS qar,
       collect(DISTINCT o.unit) AS units
LIMIT 1`,
    params: { verdicts: "Verdicts counted as a saving" },
    defaults: { verdicts: ["verified", "verified_not_g14_compliant"] },
  }),

  sitePlan: query({
    id: "site_plan",
    title: "Buildings on the site plan",
    description:
      "Each building with its location, floor area, open faults in its zones and the energy its meters of one kind recorded in the exported days.",
    statement: `
MATCH (b:Building)
CALL (b) {
  OPTIONAL MATCH (b)<-[:METERS]-(m:Meter)-[:HAS_DAY]->(d:DayProfile)
  WHERE m.kind = $energy_kind
  RETURN sum(d.kwh) AS energy_kwh, count(DISTINCT d.day) AS energy_days
}
WITH b, energy_kwh, energy_days, coalesce(b.loc, b.location) AS at
RETURN b.id AS id, coalesce(b.name, b.id) AS name, b.use_type AS use, b.floor_area_m2 AS area,
       at.longitude AS lon, at.latitude AS lat, energy_kwh, energy_days,
       size(COLLECT {
         MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(:Zone)<-[:SYMPTOM_IN]-(f:Fault)
         WHERE f.status = $status RETURN DISTINCT f.id
       }) AS open_faults
ORDER BY id LIMIT $limit`,
    params: { status: "Fault status counted as open", energy_kind: "Meter kind for energy use", limit: "Maximum buildings" },
    defaults: { status: OPEN, energy_kind: "electricity", limit: 500 },
  }),

  plants: query({
    id: "site_plants",
    title: "Cooling plants and the buildings they serve",
    description: "District cooling plants with the buildings reached through their energy transfer stations.",
    statement: `
MATCH (p:CoolingPlant)
WITH p, coalesce(p.loc, p.location) AS at
RETURN p.id AS id, coalesce(p.name, p.id) AS name, p.capacity_tr AS capacity_tr,
       at.longitude AS lon, at.latitude AS lat,
       COLLECT { MATCH (p)-[:SUPPLIES_ETS]->(:ETS)-[:SERVES_BUILDING]->(b:Building) RETURN b.id } AS buildings
ORDER BY id LIMIT $limit`,
    params: { limit: "Maximum plants" },
    defaults: { limit: 50 },
  }),

  topologyNodes: query({
    id: "topology_nodes",
    title: "Topology: equipment and spaces",
    description: "Every node on the chilled-water and air path, from plant to room.",
    statement: `
MATCH (n)
WHERE n:ThermalStorage OR n:CoolingPlant OR n:ETS OR n:Chiller OR n:AHU OR n:VAV OR n:FCU OR n:Zone OR n:Room
RETURN n.id AS id, labels(n) AS labels, coalesce(n.name, n.id) AS name
ORDER BY id LIMIT $limit`,
    params: { limit: "Maximum nodes" },
    defaults: { limit: 5000 },
  }),

  topologyEdges: query({
    id: "topology_edges",
    title: "Topology: supply relationships",
    description: "Thermal storage, chilled-water, air and space relationships between topology nodes.",
    statement: `
MATCH (a)-[r:BUFFERS|${SUPPLY}]->(b)
RETURN a.id AS s, b.id AS t, type(r) AS type
ORDER BY s, t LIMIT $limit`,
    params: { limit: "Maximum relationships" },
    defaults: { limit: 10000 },
  }),

  topologyBuildings: query({
    id: "topology_buildings",
    title: "Topology: building of each zone",
    description: "Groups zones (through floors) and energy transfer stations by building.",
    statement: `
MATCH (b:Building)
RETURN b.id AS building, coalesce(b.name, b.id) AS name,
       COLLECT { MATCH (b)-[:HAS_FLOOR]->(:Floor)-[:HAS_ZONE]->(z:Zone) RETURN z.id } AS zones,
       COLLECT { MATCH (e:ETS)-[:SERVES_BUILDING]->(b) RETURN e.id } AS ets
ORDER BY building LIMIT $limit`,
    params: { limit: "Maximum buildings" },
    defaults: { limit: 500 },
  }),

  topologyFaults: query({
    id: "topology_faults",
    title: "Topology: where open faults sit",
    description: "Equipment a fault is on, and zones where it shows symptoms, with the worst severity.",
    statement: `
MATCH (f:Fault)-[r:ON|SYMPTOM_IN]->(x)
WHERE f.status = $status
RETURN x.id AS id, type(r) AS role, count(f) AS faults, max(f.severity) AS severity
ORDER BY id LIMIT $limit`,
    params: { status: "Fault status counted as open", limit: "Maximum rows" },
    defaults: { status: OPEN, limit: 5000 },
  }),

  blastRadius: query({
    id: "fault_blast_radius",
    title: "Blast radius of a fault",
    description:
      "Everything downstream of the faulted equipment (up to five hops), and the zones where the fault shows symptoms.",
    statement: `
MATCH (f:Fault {id: $fault})-[:ON]->(source)
OPTIONAL MATCH (source)-[:${SUPPLY}*1..5]->(x)
WITH f, source, collect(DISTINCT x.id) AS downstream
RETURN source.id AS source, downstream,
       COLLECT { MATCH (f)-[:SYMPTOM_IN]->(z:Zone) RETURN z.id } AS symptoms
LIMIT 1`,
    params: { fault: "Fault id" },
    defaults: { fault: "" },
  }),

  faults: query({
    id: "faults",
    title: "Faults with rule, equipment and symptoms",
    description: "Every detected fault, open first and most severe first, with its rule and affected zones.",
    statement: `
MATCH (f:Fault)
OPTIONAL MATCH (f)-[:DETECTED_BY]->(r:Rule)
OPTIONAL MATCH (f)-[:ON]->(e)
RETURN f.id AS id, f.code AS code, f.note AS note, f.severity AS severity, f.status AS status,
       f.detected_at.epochMillis AS detected_ms, coalesce(f.valid_from, f.first_seen).epochMillis AS valid_ms,
       f.resolved_at.epochMillis AS resolved_ms, f.last_seen.epochMillis AS last_seen_ms,
       r.id AS rule_id, r.title AS rule, r.source AS rule_source,
       e.id AS equipment, coalesce(e.name, e.id) AS equipment_name, labels(e)[0] AS equipment_label,
       COLLECT { MATCH (f)-[:SYMPTOM_IN]->(z:Zone) RETURN {id: z.id, name: coalesce(z.name, z.id)} } AS zones,
       COUNT { MATCH (:Judgment)-[:ABOUT]->(f) } AS judgments
ORDER BY CASE f.status WHEN $status THEN 0 ELSE 1 END, f.severity DESC, f.id
LIMIT $limit`,
    params: { status: "Status listed first", limit: "Maximum faults" },
    defaults: { status: OPEN, limit: 500 },
  }),

  faultPath: query({
    id: "fault_evidence_path",
    title: "Evidence path of a fault",
    description: "The supply chain from the cooling source down to the faulted equipment.",
    statement: `
MATCH (f:Fault {id: $fault})-[:ON]->(source)
OPTIONAL MATCH p = (root)-[:${SUPPLY}*1..5]->(source)
WHERE NOT EXISTS { MATCH ()-[:${SUPPLY}]->(root) }
WITH source, p ORDER BY length(p) DESC LIMIT 1
RETURN CASE WHEN p IS NULL THEN [{id: source.id, name: coalesce(source.name, source.id), label: labels(source)[0]}]
       ELSE [n IN nodes(p) | {id: n.id, name: coalesce(n.name, n.id), label: labels(n)[0]}] END AS path`,
    params: { fault: "Fault id" },
    defaults: { fault: "" },
  }),

  judgments: query({
    id: "judgment_ledger",
    title: "Judgment ledger",
    description: "Each model judgment with its evidence, the intervention it recommended and the measured outcome.",
    statement: `
MATCH (j:Judgment)
OPTIONAL MATCH (j)-[:RECOMMENDS]->(i:Intervention)
OPTIONAL MATCH (i)-[:VERIFIED_BY]->(o:Outcome)
RETURN j.id AS id, j.claim AS claim, j.model AS model, j.confidence AS confidence, j.status AS status,
       toString(j.created_at) AS created_at,
       COLLECT { MATCH (j)-[:ABOUT]->(x) RETURN {id: x.id, name: coalesce(x.name, x.code, x.id), label: labels(x)[0]} } AS about,
       COLLECT { MATCH (j)-[:EVIDENCED_BY]->(q:QueryRun) RETURN {id: q.id, query_id: q.query_id, rows: q.row_count, ran_at: toString(q.at)} } AS evidence,
       CASE WHEN i IS NULL THEN NULL ELSE {id: i.id, action: i.action, status: i.status, approved_by: i.approved_by,
         applied_on: toString(coalesce(i.applied_on, i.start))} END AS intervention,
       COLLECT { MATCH (i)-[:APPLIED_TO]->(t) RETURN coalesce(t.name, t.id) } AS applied_to,
       CASE WHEN o IS NULL THEN NULL ELSE {id: o.id, unit: o.unit, saved_kwh: o.saved_kwh, ci_low: o.ci_low,
         ci_high: o.ci_high, confidence: o.confidence, saved_kwh_elec: o.saved_kwh_elec, verdict: o.verdict,
         verdict_reason: o.verdict_reason} END AS outcome
ORDER BY j.created_at DESC, j.id LIMIT $limit`,
    params: { limit: "Maximum judgments" },
    defaults: { limit: 200 },
  }),

  outcomes: query({
    id: "outcomes",
    title: "Measured outcomes",
    description:
      "Measured interventions with the verdict, the saving in the meter's own unit, its restatement as plant electricity, CO2 and money, and the baseline's Guideline 14 fitness.",
    statement: `
MATCH (i:Intervention)-[:VERIFIED_BY]->(o:Outcome)
OPTIONAL MATCH (j:Judgment)-[:RECOMMENDS]->(i)
RETURN o.id AS id, o.verdict AS verdict, o.verdict_reason AS verdict_reason, o.simulated AS simulated,
       o.meter AS meter, o.meter_kind AS meter_kind, o.unit AS unit,
       o.saved_kwh AS saved_kwh, o.saved_pct AS saved_pct, o.baseline_kwh AS baseline_kwh, o.actual_kwh AS actual_kwh,
       o.ci_low AS ci_low, o.ci_high AS ci_high, o.confidence AS confidence,
       o.plant_kw_per_tr AS plant_kw_per_tr, o.saved_kwh_elec AS saved_kwh_elec,
       o.grid_kgco2_per_kwh AS grid_kgco2_per_kwh, o.saved_tco2 AS saved_tco2,
       o.tariff_qar_per_kwh AS tariff_qar_per_kwh, o.saved_qar AS saved_qar, o.impact_assumptions AS impact_assumptions,
       o.method AS method, o.selected_baseline AS selected_baseline,
       o.cv_rmse AS cv_rmse, o.nmbe AS nmbe, o.r2 AS r2, o.baseline_meets_g14 AS baseline_meets_g14,
       o.fsu_68 AS fsu_68, o.meets_g14_fsu AS meets_g14_fsu,
       o.true_saved_kwh AS true_saved_kwh, o.true_in_interval AS true_in_interval,
       toString(o.baseline_start) AS baseline_start, toString(o.baseline_end) AS baseline_end,
       toString(o.reporting_start) AS reporting_start, toString(o.reporting_end) AS reporting_end,
       i.id AS intervention, i.title AS title, i.action AS action, toString(coalesce(i.applied_on, i.start)) AS applied_on,
       j.id AS judgment,
       COLLECT { MATCH (i)-[:APPLIED_TO]->(t) RETURN coalesce(t.name, t.id) } AS applied_to
ORDER BY o.saved_kwh_elec DESC LIMIT $limit`,
    params: { limit: "Maximum outcomes" },
    defaults: { limit: 50 },
  }),

  node: query({
    id: "node_properties",
    title: "Properties of one entity",
    description: "Labels and stored properties of the entity with this id.",
    statement: "MATCH (n {id: $id}) RETURN labels(n) AS labels, properties(n) AS props LIMIT 1",
    params: { id: "Entity id" },
    defaults: { id: "" },
  }),

  nodePoints: query({
    id: "node_points",
    title: "Telemetry points of one entity",
    description: "Brick points attached to equipment or a space, with their latest exported value.",
    statement: `
MATCH (p:Point)-[:POINT_OF]->({id: $id})
RETURN p.id AS id, coalesce(p.name, p.id) AS name, p.brick_class AS brick_class, p.unit AS unit,
       p.last_value AS value
ORDER BY id LIMIT 100`,
    params: { id: "Entity id" },
    defaults: { id: "" },
  }),

  nodeFaults: query({
    id: "node_faults",
    title: "Faults on or around one entity",
    description: "Faults detected on this equipment, or showing symptoms in this zone.",
    statement: `
MATCH (f:Fault)-[r:ON|SYMPTOM_IN]->({id: $id})
OPTIONAL MATCH (f)-[:DETECTED_BY]->(rule:Rule)
RETURN f.id AS id, f.code AS code, f.severity AS severity, f.status AS status, type(r) AS role, rule.title AS rule
ORDER BY severity DESC, id LIMIT 50`,
    params: { id: "Entity id" },
    defaults: { id: "" },
  }),

  nodeContext: query({
    id: "node_context",
    title: "Upstream chain and downstream reach",
    description: "The supply path from the cooling source to this entity, and how many zones and rooms it reaches.",
    statement: `
MATCH (n {id: $id})
OPTIONAL MATCH up = (root)-[:${SUPPLY}*1..6]->(n)
WHERE NOT EXISTS { MATCH ()-[:${SUPPLY}]->(root) }
WITH n, up ORDER BY length(up) DESC LIMIT 1
RETURN CASE WHEN up IS NULL THEN [] ELSE [x IN nodes(up) | {id: x.id, name: coalesce(x.name, x.id), label: labels(x)[0]}] END AS upstream,
       size(COLLECT { MATCH (n)-[:${SUPPLY}*0..5]->(z:Zone) RETURN DISTINCT z.id }) AS zones,
       size(COLLECT { MATCH (n)-[:${SUPPLY}*0..6]->(r:Room) RETURN DISTINCT r.id }) AS rooms,
       COLLECT { MATCH (m:Meter)-[:METERS]->(n) RETURN m.id } AS meters`,
    params: { id: "Entity id" },
    defaults: { id: "" },
  }),

  similarDays: query({
    id: "days_like_this",
    title: "Days like this (vector search)",
    description:
      "The load shapes most similar to one day's 24-hour profile, from the same building, by cosine similarity over the DayProfile vector index.",
    statement: `
MATCH (d:DayProfile {id: $day})
MATCH (other:DayProfile)
  SEARCH other IN (VECTOR INDEX day_profile_shape FOR d.shape WHERE other.building = d.building LIMIT 6)
  SCORE AS score
WHERE other.id <> d.id
RETURN other.id AS day, toString(other.day) AS date, round(score, 4) AS similarity, other.kwh AS kwh
ORDER BY similarity DESC LIMIT 5`,
    params: { day: "DayProfile id" },
    defaults: { day: "" },
  }),

  faultSearch: query({
    id: "fault_note_search",
    title: "Search fault notes (full text)",
    description: "Full-text search over fault codes and notes, with fuzzy matching (try damper~1 or valve).",
    statement: `
MATCH (f:Fault)
  SEARCH f IN (FULLTEXT INDEX fault_text FOR $text LIMIT 10)
  SCORE AS score
RETURN f.id AS fault, f.code AS code, f.status AS status, round(score, 3) AS score, f.note AS note
ORDER BY score DESC LIMIT 10`,
    params: { text: "Lucene query, e.g. valve or damper~1" },
    defaults: { text: "valve" },
  }),

  zonesPerAhu: query({
    id: "zones_per_ahu",
    title: "Zones and rooms per air handler",
    description: "A three-hop traversal: AHU to VAV boxes to zones to rooms.",
    statement: `
MATCH (a:AHU)-[:FEEDS]->(:VAV)-[:SERVES]->(z:Zone)
OPTIONAL MATCH (z)-[:HAS_ROOM]->(r:Room)
RETURN a.id AS ahu, count(DISTINCT z) AS zones, count(r) AS rooms, round(sum(r.area_m2)) AS area_m2
ORDER BY zones DESC, ahu LIMIT $limit`,
    params: { limit: "Maximum rows" },
    defaults: { limit: 25 },
  }),
} satisfies Record<string, AppQuery>;

/** Queries offered in the console's "Explorer" list, in display order. */
export const EXPLORER_QUERIES: AppQuery[] = [
  Q.zonesPerAhu,
  Q.faultSearch,
  Q.similarDays,
  Q.blastRadius,
  Q.faultPath,
  Q.faults,
  Q.judgments,
  Q.outcomes,
  Q.sitePlan,
  Q.overview,
  Q.nodeContext,
];
