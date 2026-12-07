/**
 * Parity: a catalogue query on a bundle gives the same rows, and the same digest, in the browser's engine (Relate
 * WASM) as `relate query` gives from the CLI on the same bundle. Both copies are built by the same statements
 * (`prepareStore` in WASM, `loadSteps` replayed through the CLI into a temporary directory store), and the CLI then
 * opens that store read-only for the queries.
 *
 * It runs every query a swapped Dataset field reads, then every catalogue query, with parameters taken from the
 * bundle itself. It needs the Relate CLI on PATH; without one the suite is skipped, unless `BARID_PARITY=1` (as in
 * CI), which turns a missing CLI into a failure.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterAll, describe, expect, it } from "vitest";

import { READ } from "@/data/source-wasm";
import { bundle, bundleIndex, newDb, portfolioEntry } from "@/test/relate";

import { Catalogue, isQueryId, PARAMS, type QueryId } from "./catalogue";
import { rowsDigest } from "./digest";
import { Engine, prepareStore } from "./engine";
import { loadSteps } from "./loader";
import type { CatalogQuery, Graph, Params, Row } from "./types";

const ENV = { ...process.env, DO_NOT_TRACK: "1", RELATE_AGENT_MODE: "0" };
const PORTFOLIO = "qa-doh-portfolio";

function cliVersion(): string | null {
  try {
    return execFileSync("relate", ["--version"], { env: ENV, encoding: "utf8" }).split("\n")[0] ?? null;
  } catch {
    return null;
  }
}

const version = cliVersion();
const required = process.env.BARID_PARITY === "1";

/** One CLI statement over a directory store; each parameter travels as a JSON file, so lists and nulls keep their type. */
function cli(store: string, statement: string, params: Params, readOnly: boolean): string {
  const files = mkdtempSync(join(tmpdir(), "barid-params-"));
  try {
    const args = ["query", "-d", store, "--no-agent-mode", "--mode", "envelope", "--timeout", "30s"];
    if (readOnly) args.push("--read-only");
    for (const [name, value] of Object.entries(params)) {
      const file = join(files, `${name}.json`);
      writeFileSync(file, JSON.stringify(value));
      args.push("--fetch-params", `${name}=${file}`);
    }
    args.push("-c", statement);
    return execFileSync("relate", args, { env: ENV, encoding: "utf8", maxBuffer: 64 * 1024 * 1024, stdio: "pipe" });
  } finally {
    rmSync(files, { recursive: true, force: true });
  }
}

function cliStore(schema: readonly string[], graph: Graph, types: Parameters<typeof loadSteps>[1]): string {
  const store = mkdtempSync(join(tmpdir(), "barid-parity-"));
  for (const statement of schema) cli(store, statement, {}, false);
  for (const step of loadSteps(graph, types)) cli(store, step.statement, step.params ?? {}, false);
  return store;
}

function catalogueOf(id: string): CatalogQuery[] {
  const file = new URL(`../../public/data/${id}/catalog.json`, import.meta.url);
  return (JSON.parse(readFileSync(fileURLToPath(file), "utf8")) as { queries: CatalogQuery[] }).queries;
}

/** Parameters for every catalogue query, from ids and days the bundle holds. */
function casesFrom(graph: Graph): [QueryId, Params][] {
  const ids = (label: string) => graph.nodes.filter((n) => n.labels.includes(label)).map((n) => n.id).sort();
  const first = (label: string) => ids(label)[0] ?? "";
  const labelOf = new Map(graph.nodes.map((n) => [n.id, n.labels]));
  const zoneFault = graph.rels.find((r) => r.type === "ON" && labelOf.get(r.t)?.includes("Zone"))?.s ?? first("Fault");
  const days = graph.nodes.filter((n) => n.labels.includes("DayProfile")).map((n) => String(n.props.day)).sort();
  const since = days[0] ?? "2025-01-01";
  const until = days.at(-1) ?? "2025-12-31";
  const building = first("Building");
  const fault = first("Fault");
  const taught = graph.rels.filter((r) => r.type === "SCHEDULED_IN").map((r) => r.t).sort()[0] ?? first("Room");
  const card = first("InboxItem");
  const entry = graph.nodes.find((n) => n.labels.includes("SearchEntry"));
  const vector = (entry?.props.embedding as { values?: number[] } | undefined)?.values ?? [];
  const guestZones = new Set(graph.rels.filter((r) => r.type === "HAS_ROOM" && labelOf.get(r.t)?.includes("GuestRoom")).map((r) => r.s));
  const roomFindings = graph.rels.filter((r) => r.type === "ON" && guestZones.has(r.t)).map((r) => r.s).sort();
  const window = { since, until };
  const cases: Record<QueryId, Params> = {
    agent_affected: { id: first("AHU"), limit: 500, ...window },
    agent_calendar: window,
    agent_campus_overview: { limit: 100 },
    agent_connection: { from: first("Zone"), groups: 2, limit: 100, through: null, to: first("CoolingPlant") },
    agent_daily_energy: { building, limit: 100, ...window },
    agent_energy_by_day_type: { building, ...window },
    agent_entity_lookup: { ids: [building, fault, first("AHU"), "no-such-id"] },
    agent_equipment: { id: first("AHU") },
    agent_ets_capacity: { ets: null, ...window },
    agent_fault_detail: { fault },
    agent_fault_severity: { ids: ids("Fault").slice(0, 10) },
    agent_expected_use: { limit: 500, space: taught, ...window },
    agent_faults: { building: null, limit: 1000, rule: null, since: null, status: null, until: null },
    agent_feedback_in_force: { at: "2026-12-03T09:00:00+03:00", known_at: null, limit: 500, subject: null },
    agent_hourly_profile: { building, day_type: null, ...window },
    agent_inbox: { building: null, limit: 500 },
    agent_judgment_trace: { judgment: first("Judgment") },
    agent_ledger_accuracy: { model: null },
    agent_memory_trail: { card, limit: 50 },
    agent_meter_subtree: { limit: 500, meter: first("Meter") },
    agent_observability: { ids: [building, first("Zone"), first("AHU")] },
    agent_outcome_lookup: { ids: ids("Intervention") },
    agent_room_stays: { limit: 500, space: building, ...window },
    agent_saving_days: { day_types: ["term", "break", "ramadan", "saturday", "closed"], fault: zoneFault },
    agent_saving_zone_inputs: { fault: zoneFault },
    agent_schema_examples: {},
    agent_search: { kinds: ["card", "equipment", "finding", "note", "room", "rule"], limit: 50, text: "cooling", vector },
    agent_similar_days: { day: first("DayProfile"), k: 5 },
    agent_store_horizon: {},
    agent_stream_health: { id: first("AHU"), limit: 100 },
    agent_whatif_preview: { id: first("InboxItem"), limit: 20 },
    agent_zone_occupancy: { building, limit: 100 },
    fdd_blast_radius: { building: null, limit: 50, rules: null },
    fdd_fault_context: { fault },
    fdd_fault_search: { building: null, limit: 20, status: null, text: "cooling" },
    fdd_open_faults: { building: null, limit: 100, min_severity: null },
    fdd_room_findings: { card: null, limit: 1000 },
    fdd_shared_cause: { findings: roomFindings.slice(0, 200), limit: 100, scope: null },
    fl_client_signature: { use_groups: ["Education", "Office", "Other"] },
    fl_contamination: { client: "panther", round: 1 },
    fl_model_lineage: { model: "fedavg/global" },
    fl_similar_clients: { k: 3, signature: [0, 0, 0, 0] },
    mv_anomalies: { limit: 500, meter: null, since: null, until: null },
    mv_outcomes: { limit: 100 },
    mv_unverified_interventions: { limit: 100 },
    portfolio_energy_by_month: { building: null, limit: 500, ...window },
    portfolio_outcomes: { limit: 100 },
    portfolio_repeat_causes: { limit: 100, min_sites: 1 },
    portfolio_rule_waste: { limit: 100 },
    portfolio_sites: {},
    web_audit_events: { limit: 500 },
    web_card_notices: { card },
    web_day_shapes: { days: ids("DayProfile").slice(0, 50) },
    web_explore_campus: {},
    web_explore_faults: {},
    web_explore_rules: {},
    web_live_state: { site: first("Site") },
    web_savings_outcomes: { limit: 50 },
    web_savings_waiting: { limit: 50 },
    web_today_context: { limit: 500 },
    web_today_outcome: { card },
    web_today_path: { card },
  };
  const swapped = Object.values(READ).map((spec): [QueryId, Params] => [spec.query, spec.params]);
  return [...swapped, ...Object.entries(cases).filter(([id]) => isQueryId(id)).map(([id, p]): [QueryId, Params] => [id as QueryId, p])];
}

interface Outcome {
  columns: string[];
  rows: Row[];
  digest: string;
}

describe.skipIf(!version && !required).each(bundleIndex())("parity with the Relate CLI on bundle $id", ({ id }) => {
  const { manifest, graph } = bundle(id);
  const queries = catalogueOf(id);
  const statementOf = new Map(queries.map((q) => [q.id, q.statement]));
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const wasm = new Catalogue(new Engine(db, "memory"), queries);
  const store = version ? cliStore(manifest.schema, graph, manifest.types) : "";

  afterAll(() => {
    if (store) rmSync(store, { recursive: true, force: true });
  });

  it("uses the CLI release the browser engine matches", () => {
    expect(version).toBe(`Relate v${manifest.versions.relate}`);
  });

  it("covers every catalogue query", () => {
    expect(new Set(casesFrom(graph).map(([q]) => q))).toEqual(new Set(Object.keys(PARAMS)));
  });

  it.each(casesFrom(graph))("%s gives the same rows and digest", async (query, params) => {
    const browser: Outcome | Error = await wasm.run(query, params).catch((e: unknown) => e as Error);
    let wire: string;
    try {
      wire = cli(store, statementOf.get(query) ?? "", params, true);
    } catch (failed) {
      // A query the bundle cannot answer (a federation query on a campus) fails in both engines, with the same code.
      const code = /\b([A-Z]\w+): /.exec(String((failed as { stderr?: unknown }).stderr))?.[1] ?? "";
      expect(browser).toBeInstanceOf(Error);
      expect((browser as Error).message).toContain(code);
      return;
    }
    expect(browser).not.toBeInstanceOf(Error);
    const fromWasm = browser as Outcome;
    const envelope = JSON.parse(wire) as { columns: string[]; rows: Row[] };
    expect(fromWasm.columns).toEqual(envelope.columns);
    expect(fromWasm.rows).toEqual(envelope.rows);
    expect(fromWasm.digest).toBe(await rowsDigest(wire));
  });
});

/**
 * The portfolio bundle answers as the committed portfolio store does: each `portfolio_*` query, run in the browser's
 * engine on the bundle, gives the rows and the digest the CLI gives on `stores/qa-doh-portfolio.rl`, opened read-only.
 */
describe.skipIf((!version && !required) || !portfolioEntry())("parity of the portfolio bundle with its store", () => {
  const { manifest, graph } = bundle(PORTFOLIO);
  const queries = catalogueOf(PORTFOLIO);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const wasm = new Catalogue(new Engine(db, "memory"), queries);
  const store = fileURLToPath(new URL("../../../stores/qa-doh-portfolio.rl", import.meta.url));
  const cases: [QueryId, Params][] = [
    ["portfolio_sites", {}],
    ["portfolio_energy_by_month", { building: null, since: "2024-01-01", until: "2026-12-31", limit: 500 }],
    ["portfolio_outcomes", { limit: 100 }],
    ["portfolio_rule_waste", { limit: 100 }],
    ["portfolio_repeat_causes", { limit: 100, min_sites: 1 }],
  ];

  it("ships the five portfolio queries and no other", () => {
    expect(queries.map((q) => q.id).sort()).toEqual(cases.map(([q]) => q).sort());
  });

  it.each(cases)("%s gives the store's rows and digest", async (query, params) => {
    const browser = await wasm.run(query, params);
    const wire = cli(store, queries.find((q) => q.id === query)?.statement ?? "", params, true);
    const envelope = JSON.parse(wire) as { columns: string[]; rows: Row[] };
    expect(browser.rows.length).toBeGreaterThan(0);
    expect(browser.columns).toEqual(envelope.columns);
    expect(browser.rows).toEqual(envelope.rows);
    expect(browser.digest).toBe(await rowsDigest(wire));
  });
});
