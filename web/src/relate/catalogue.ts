/**
 * The catalogue as the browser runs it: queries by id with typed parameters, never free text.
 *
 * The statements come from the bundle's `catalog.json`, which `barid export` writes from `queries/catalog/*.cypher`
 * with the store it read. This module types their parameters. `PARAMS` gives each parameter a kind; the TypeScript
 * types follow from it, and every run is checked against those kinds and against the names the bundle declares.
 * A test keeps `PARAMS` and the committed bundles' catalogues in step.
 */
import { rowsDigest } from "./digest";
import type { Engine } from "./engine";
import type { CatalogQuery, Params, RunProfile, RunResult } from "./types";

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/** What each parameter kind accepts. A kind with a trailing `?` also accepts null. */
const KINDS = {
  string: (v: unknown) => typeof v === "string",
  /** A local date, `YYYY-MM-DD`. */
  date: (v: unknown) => typeof v === "string" && DAY.test(v),
  int: (v: unknown) => Number.isSafeInteger(v),
  number: (v: unknown) => typeof v === "number" && Number.isFinite(v),
  strings: (v: unknown) => Array.isArray(v) && v.every((x) => typeof x === "string"),
  numbers: (v: unknown) => Array.isArray(v) && v.every((x) => typeof x === "number" && Number.isFinite(x)),
} as const;

type Kind = keyof typeof KINDS;
type ParamKind = Kind | `${Kind}?`;

interface KindValue {
  string: string;
  date: string;
  int: number;
  number: number;
  strings: readonly string[];
  numbers: readonly number[];
}

type ValueOf<K> = K extends `${infer B extends Kind}?` ? KindValue[B] | null : K extends Kind ? KindValue[K] : never;

/** Every catalogue query's parameters, by kind. */
export const PARAMS = {
  agent_affected: { id: "string", limit: "int", since: "date", until: "date" },
  agent_calendar: { since: "date", until: "date" },
  agent_campus_overview: { limit: "int" },
  agent_connection: { from: "string", groups: "int", limit: "int", through: "string?", to: "string" },
  agent_daily_energy: { building: "string", limit: "int", since: "date", until: "date" },
  agent_energy_by_day_type: { building: "string", since: "date", until: "date" },
  agent_entity_lookup: { ids: "strings" },
  agent_equipment: { id: "string" },
  agent_ets_capacity: { ets: "string?", since: "date", until: "date" },
  agent_expected_use: { limit: "int", since: "date", space: "string", until: "date" },
  agent_fault_detail: { fault: "string" },
  agent_fault_severity: { ids: "strings" },
  agent_faults: { building: "string?", limit: "int", rule: "string?", since: "date?", status: "string?", until: "date?" },
  agent_feedback_in_force: { at: "string", known_at: "string?", limit: "int", subject: "string?" },
  agent_hourly_profile: { building: "string", day_type: "string?", since: "date", until: "date" },
  agent_inbox: { building: "string?", limit: "int" },
  agent_judgment_trace: { judgment: "string" },
  agent_ledger_accuracy: { model: "string?" },
  agent_memory_trail: { card: "string", limit: "int" },
  agent_meter_subtree: { limit: "int", meter: "string" },
  agent_observability: { ids: "strings" },
  agent_outcome_lookup: { ids: "strings" },
  agent_room_stays: { limit: "int", since: "date", space: "string", until: "date" },
  agent_saving_days: { day_types: "strings", fault: "string" },
  agent_saving_zone_inputs: { fault: "string" },
  agent_schema_examples: {},
  agent_search: { kinds: "strings", limit: "int", text: "string", vector: "numbers" },
  agent_similar_days: { day: "string", k: "int" },
  agent_store_horizon: {},
  agent_stream_health: { id: "string", limit: "int" },
  agent_whatif_preview: { id: "string", limit: "int" },
  agent_zone_occupancy: { building: "string", limit: "int" },
  fdd_blast_radius: { building: "string?", limit: "int", rules: "strings?" },
  fdd_fault_context: { fault: "string" },
  fdd_fault_search: { building: "string?", limit: "int", status: "string?", text: "string" },
  fdd_open_faults: { building: "string?", limit: "int", min_severity: "number?" },
  fdd_room_findings: { card: "string?", limit: "int" },
  fdd_shared_cause: { findings: "strings", limit: "int", scope: "strings?" },
  fl_client_signature: { use_groups: "strings" },
  fl_contamination: { client: "string", round: "int" },
  fl_model_lineage: { model: "string" },
  fl_similar_clients: { k: "int", signature: "numbers" },
  mv_anomalies: { limit: "int", meter: "string?", since: "date?", until: "date?" },
  mv_outcomes: { limit: "int" },
  mv_unverified_interventions: { limit: "int" },
  portfolio_energy_by_month: { building: "string?", limit: "int", since: "date", until: "date" },
  portfolio_outcomes: { limit: "int" },
  portfolio_repeat_causes: { limit: "int", min_sites: "int" },
  portfolio_rule_waste: { limit: "int" },
  portfolio_sites: {},
  web_audit_events: { limit: "int" },
  web_card_notices: { card: "string" },
  web_day_shapes: { days: "strings" },
  web_explore_campus: {},
  web_explore_faults: {},
  web_explore_rules: {},
  web_live_state: { site: "string" },
  web_savings_outcomes: { limit: "int" },
  web_savings_waiting: { limit: "int" },
  web_today_context: { limit: "int" },
  web_today_outcome: { card: "string" },
  web_today_path: { card: "string" },
} as const satisfies Record<string, Record<string, ParamKind>>;

export type QueryId = keyof typeof PARAMS;

/** The parameters of one catalogue query, typed; every one is required (a nullable one takes null). */
export type QueryParams<Id extends QueryId> = { -readonly [P in keyof (typeof PARAMS)[Id]]: ValueOf<(typeof PARAMS)[Id][P]> };

export function isQueryId(id: string): id is QueryId {
  return Object.hasOwn(PARAMS, id);
}

/** A run the catalogue refuses before it reaches the engine: an unknown id or a wrong parameter. */
export class CatalogueError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CatalogueError";
  }
}

function accepts(kind: ParamKind, value: unknown): boolean {
  if (kind.endsWith("?")) return value === null || KINDS[kind.slice(0, -1) as Kind](value);
  return KINDS[kind as Kind](value);
}

/** Refuse a run whose parameters differ from what the query declares, by name or by kind. */
export function checkParams(query: Pick<CatalogQuery, "id" | "params">, params: Params): void {
  if (!isQueryId(query.id)) throw new CatalogueError(`The explorer has no parameter types for "${query.id}".`);
  const kinds: Readonly<Record<string, ParamKind>> = PARAMS[query.id];
  const declared = Object.keys(query.params).sort();
  if (declared.join() !== Object.keys(kinds).sort().join()) {
    throw new CatalogueError(`"${query.id}" takes ${declared.join(", ") || "no parameters"} in this bundle, which the explorer does not expect.`);
  }
  for (const name of Object.keys(params)) {
    if (!Object.hasOwn(kinds, name)) throw new CatalogueError(`"${query.id}" has no parameter "${name}".`);
  }
  for (const [name, kind] of Object.entries(kinds)) {
    if (!Object.hasOwn(params, name)) throw new CatalogueError(`"${query.id}" needs "${name}" (pass null for none).`);
    if (!accepts(kind, params[name])) throw new CatalogueError(`"${query.id}" needs "${name}" as ${kind.replace("?", " or null")}.`);
  }
}

/** Runs the bundle's catalogue queries over a loaded engine, by id. */
export class Catalogue {
  private readonly engine: Engine;
  private readonly queries: ReadonlyMap<string, CatalogQuery>;

  constructor(engine: Engine, queries: readonly CatalogQuery[]) {
    this.engine = engine;
    this.queries = new Map(queries.map((q) => [q.id, q]));
  }

  /**
   * Rows by column name, the digest of the columns and rows, and the time the engine took, in ms. With `profile`, the
   * same statement runs again under PROFILE and its plan's counts are added; the time stays the plain run's.
   */
  async run(id: string, params: Params, profile = false): Promise<RunResult> {
    const query = this.queries.get(id);
    if (!query) throw new CatalogueError(`"${id}" is not in this bundle's catalogue.`);
    checkParams(query, params);
    const started = performance.now();
    const { result, wire } = this.engine.read(query.statement, params);
    const ms = performance.now() - started;
    const run: RunResult = { id, columns: result.columns, rows: result.rows, digest: await rowsDigest(wire), ms };
    if (profile) run.profile = profileOf(this.engine.read(`PROFILE ${query.statement}`, params).result.plan);
    return run;
  }
}

interface PlanNode {
  actual?: { db_hits?: unknown; neighbor_walks?: unknown } | null;
  children?: unknown;
}

/** A PROFILE plan's counts, summed over its operators (`relate.plan/v1`). */
export function profileOf(plan: unknown): RunProfile {
  const total: RunProfile = { dbHits: 0, walks: 0, operators: 0 };
  const visit = (node: unknown) => {
    if (node === null || typeof node !== "object") return;
    const n = node as PlanNode;
    total.operators += 1;
    total.dbHits += Number(n.actual?.db_hits ?? 0) || 0;
    total.walks += Number(n.actual?.neighbor_walks ?? 0) || 0;
    if (Array.isArray(n.children)) n.children.forEach(visit);
  };
  visit((plan as { root?: unknown } | null)?.root);
  return total;
}
