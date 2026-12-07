/**
 * The portfolio, read from the visitor's own copy of the portfolio store: its bundle (`public/data/qa-doh-portfolio/`,
 * both sites added up per building, nothing below a building) loaded into its own Relate engine, read-only. The
 * screen runs the five `portfolio_*` catalogue queries on it and shapes their rows here; it never loads a site graph.
 */
import { useEffect, useState } from "react";

import { bundleFile } from "@/data/fields/bundle";
import type { Read } from "@/data/fields/today";
import { HOTEL_SITE } from "@/data/hotel";
import type { Site } from "@/data/prefs";
import { DataError, LOAD_TIMEOUT_MS, unreachableText } from "@/data/source";
import { ENGINE_TIMEOUT_MS, QUERY_TIMEOUT_MS, SITE } from "@/data/source-wasm";
import type { QueryId, QueryParams } from "@/relate/catalogue";
import type { RelateClient } from "@/relate/client";
import type { Manifest, Row, RunResult } from "@/relate/types";

export const PORTFOLIO = "qa-doh-portfolio";

/** What the portfolio leaves out, and the store checks that hold it (`queries/checks/portfolio_*`). */
export const CHECKS = ["portfolio_aggregates_only", "portfolio_links_back", "portfolio_tallies"] as const;

/** The manifest's own fields beyond a site bundle's: the site stores the portfolio adds up. */
export interface PortfolioManifest extends Manifest {
  built_from: { store: string; site: string; title: string; fingerprint: string; nodes: number; relationships: number }[];
}

export interface MeasuredFix {
  intervention: string;
  building: string;
  kind: string;
  verdict: string;
  /** Electricity saved over the reporting period, kWh. */
  kwh: number;
  low: number | null;
  high: number | null;
  /** The likely range includes zero: the saving is not proven yet. */
  includesZero: boolean;
  from: string;
  to: string;
}

export interface SiteCard {
  site: string;
  name: string;
  store: string;
  /** The app's site the card opens, by the store that holds its detail; null for a store the app does not show. */
  app: Site | null;
  buildings: number;
  floorArea: number;
  /** Findings the rules left open. */
  openFindings: number;
  /** Cards that need a person (the store's `open_cards` column); null until the portfolio store carries it. */
  openCards: number | null;
  openKwhPerYear: number | null;
  lastMonth: string;
  kwh12: number;
  kwhPerM2: number | null;
  /** Electricity by month over the window, every building added, oldest first. */
  months: { month: string; kwh: number }[];
  /** The fix measured best at the site (verified first, then by kWh saved), or null. */
  fix: MeasuredFix | null;
}

export interface RuleRow {
  rule: string;
  title: string;
  kwhPerYear: number | null;
  open: number;
  findings: number;
  safety: boolean;
  sites: string[];
  openIn: string[];
}

export interface CauseRow {
  cause: string;
  sites: string[];
  open: number;
  findings: number;
  /** Per site, the open findings and all of them. */
  places: { site: string; open: number; findings: number }[];
  fixes: { intervention: string; site: string; building: string; verdict: string; kwh: number }[];
}

/** A run with the parameters it ran with, for its query chip. */
export interface Ran {
  query: QueryId;
  params: Record<string, unknown>;
  result: RunResult;
}

export interface Portfolio {
  manifest: PortfolioManifest;
  sites: SiteCard[];
  /** The months on the shared scale, oldest first. */
  months: string[];
  /** The largest month of any site: the top of the shared scale. */
  peak: number;
  rules: RuleRow[];
  causes: CauseRow[];
  statements: ReadonlyMap<string, { title: string; statement: string }>;
  runs: { sites: Ran; energy: Ran; outcomes: Ran; rules: Ran; causes: Ran };
}

// --- Shaping ------------------------------------------------------------------------------------------------------

const str = (v: unknown, what: string): string => {
  if (typeof v !== "string") throw new Error(`${what} is not text`);
  return v;
};
const num = (v: unknown, what: string): number => {
  if (typeof v !== "number" || !Number.isFinite(v)) throw new Error(`${what} is not a number`);
  return v;
};
const numOrNull = (v: unknown, what: string): number | null => (v === null ? null : num(v, what));
const strs = (v: unknown, what: string): string[] => {
  if (!Array.isArray(v) || !v.every((x) => typeof x === "string")) throw new Error(`${what} is not a list of text`);
  return v;
};
const records = (v: unknown, what: string): Record<string, unknown>[] => {
  if (!Array.isArray(v) || !v.every((x) => x !== null && typeof x === "object" && !Array.isArray(x))) throw new Error(`${what} is not a list of maps`);
  return v as Record<string, unknown>[];
};

/** The app's site for a site store: the campus's or the hotel's bundle. */
export function appSite(store: string): Site | null {
  if (store === SITE) return "campus";
  if (store === HOTEL_SITE) return "hotel";
  return null;
}

/** "2026-10" and 12: the first and last day of the twelve months that end with it. */
export function window12(lastMonth: string): { since: string; until: string } {
  const m = /^(\d{4})-(\d{2})$/.exec(lastMonth);
  if (!m) throw new Error(`"${lastMonth}" is not a month`);
  const year = Number(m[1]);
  const month = Number(m[2]);
  const first = new Date(Date.UTC(year, month - 12, 1));
  const last = new Date(Date.UTC(year, month, 0));
  return { since: first.toISOString().slice(0, 10), until: last.toISOString().slice(0, 10) };
}

export function fixOf(row: Row): MeasuredFix {
  const low = numOrNull(row.ci_low_kwh, "an outcome's low end");
  const high = numOrNull(row.ci_high_kwh, "an outcome's high end");
  return {
    intervention: str(row.intervention, "an outcome's intervention"),
    building: str(row.building, "an outcome's building"),
    kind: str(row.kind, "an outcome's kind"),
    verdict: str(row.verdict, "an outcome's verdict"),
    kwh: num(row.saved_kwh, "an outcome's saving"),
    low,
    high,
    includesZero: low !== null && high !== null && low <= 0 && high >= 0,
    from: str(row.reporting_start, "an outcome's start"),
    to: str(row.reporting_end, "an outcome's end"),
  };
}

/** `portfolio_sites`, `portfolio_energy_by_month` and `portfolio_outcomes`: one card per site, on one shared scale. */
export function sitesOf(sites: Pick<RunResult, "rows">, energy: Pick<RunResult, "rows">, outcomes: Pick<RunResult, "rows">): { cards: SiteCard[]; months: string[]; peak: number } {
  const bySite = new Map<string, Map<string, number>>();
  const months = new Set<string>();
  for (const row of energy.rows) {
    const site = str(row.site, "a month's site");
    const month = str(row.month, "a month");
    months.add(month);
    const kwh = bySite.get(site) ?? new Map<string, number>();
    kwh.set(month, (kwh.get(month) ?? 0) + num(row.kwh, "a month's kWh"));
    bySite.set(site, kwh);
  }
  const ordered = [...months].sort();
  // Outcomes come verified first, then by kWh saved: the first of a site is its best.
  const best = new Map<string, MeasuredFix>();
  for (const row of outcomes.rows) {
    const site = str(row.site, "an outcome's site");
    if (!best.has(site)) best.set(site, fixOf(row));
  }
  let peak = 0;
  const cards = sites.rows.map((row): SiteCard => {
    const site = str(row.site, "a site");
    const store = str(row.store, "a site's store");
    const kwh = bySite.get(site) ?? new Map<string, number>();
    const series = ordered.map((month) => ({ month, kwh: kwh.get(month) ?? 0 }));
    for (const m of series) peak = Math.max(peak, m.kwh);
    return {
      site,
      name: str(row.name, "a site's name"),
      store,
      app: appSite(store),
      buildings: num(row.buildings, "a site's buildings"),
      floorArea: num(row.floor_area_m2, "a site's floor area"),
      openFindings: num(row.open_findings, "a site's open findings"),
      openCards: row.open_cards === undefined ? null : numOrNull(row.open_cards, "a site's open cards"),
      openKwhPerYear: numOrNull(row.open_kwh_per_year, "a site's open kWh"),
      lastMonth: str(row.last_month, "a site's last month"),
      kwh12: num(row.kwh_last_12_months, "a site's kWh"),
      kwhPerM2: numOrNull(row.kwh_per_m2_last_12_months, "a site's kWh per m²"),
      months: series,
      fix: best.get(site) ?? null,
    };
  });
  return { cards, months: ordered, peak };
}

/** `portfolio_rule_waste`: the rules with something open, in the query's order (kWh a year first). */
export function rulesOf({ rows }: Pick<RunResult, "rows">): RuleRow[] {
  return rows
    .map(
      (row): RuleRow => ({
        rule: str(row.rule, "a rule"),
        title: str(row.title, "a rule's title"),
        kwhPerYear: numOrNull(row.open_kwh_per_year, "a rule's kWh"),
        open: num(row.open_findings, "a rule's open findings"),
        findings: num(row.findings, "a rule's findings"),
        safety: row.safety_floor === true,
        sites: strs(row.sites, "a rule's sites"),
        openIn: strs(row.open_in, "a rule's buildings"),
      }),
    )
    .filter((r) => r.open > 0);
}

/** `portfolio_repeat_causes` (every cause): the ones found on more than one site, or with a fix measured somewhere. */
export function causesOf({ rows }: Pick<RunResult, "rows">): CauseRow[] {
  return rows
    .map((row): CauseRow => {
      const places = new Map<string, { site: string; open: number; findings: number }>();
      for (const p of records(row.places, "a cause's places")) {
        const site = str(p.site, "a place's site");
        const at = places.get(site) ?? { site, open: 0, findings: 0 };
        at.open += num(p.open_findings, "a place's open findings");
        at.findings += num(p.findings, "a place's findings");
        places.set(site, at);
      }
      return {
        cause: str(row.cause, "a cause"),
        sites: strs(row.sites, "a cause's sites"),
        open: num(row.open_findings, "a cause's open findings"),
        findings: num(row.findings, "a cause's findings"),
        places: [...places.values()],
        fixes: records(row.measured_fixes, "a cause's fixes").map((f) => ({
          intervention: str(f.intervention, "a fix's intervention"),
          site: str(f.site, "a fix's site"),
          building: str(f.building, "a fix's building"),
          verdict: str(f.verdict, "a fix's verdict"),
          kwh: num(f.saved_kwh, "a fix's saving"),
        })),
      };
    })
    .filter((c) => c.sites.length > 1 || c.fixes.length > 0);
}

/** A cause id in words: "low_delta_t" reads "Low delta-T". */
export function causeWords(cause: string): string {
  const words = cause.replace(/_t$/, "-T").replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function statementsOf(json: unknown): Map<string, { title: string; statement: string }> {
  const queries = (json as { queries?: unknown } | null)?.queries;
  return new Map(
    records(queries, "the portfolio's catalog.json").map((q) => [str(q.id, "a query id"), { title: str(q.title, "a query title"), statement: str(q.statement, "a statement") }]),
  );
}

// --- The engine ---------------------------------------------------------------------------------------------------

async function fetchManifest(): Promise<PortfolioManifest> {
  let response: Response;
  try {
    response = await fetch(new URL(`data/${PORTFOLIO}/manifest.json`, document.baseURI), { signal: AbortSignal.timeout(LOAD_TIMEOUT_MS) });
  } catch (cause) {
    if (!navigator.onLine) throw new DataError("offline", "You are offline, and Barid has no portfolio data saved yet.", { cause });
    throw new DataError("unreachable", unreachableText(), { cause });
  }
  if (!response.ok) throw new DataError("unreachable", `Barid could not load the portfolio (HTTP ${String(response.status)}).`);
  return (await response.json()) as PortfolioManifest;
}

let engine: Promise<{ client: RelateClient; manifest: PortfolioManifest }> | null = null;

/** The portfolio's own engine: started on first use, once per page, and again if its worker has stopped. */
async function portfolioEngine(): Promise<{ client: RelateClient; manifest: PortfolioManifest }> {
  if (engine) {
    const open = await engine.catch(() => null);
    if (open?.client.alive) return open;
    engine = null;
  }
  const started = (async () => {
    const manifest = await fetchManifest();
    const { RelateClient } = await import("@/relate/client");
    const client = new RelateClient();
    try {
      await client.open(manifest, new URL(`data/${PORTFOLIO}/`, document.baseURI).href, () => undefined, ENGINE_TIMEOUT_MS);
    } catch (error) {
      client.dispose();
      throw error;
    }
    return { client, manifest };
  })();
  engine = started;
  started.catch(() => {
    if (engine === started) engine = null;
  });
  return started;
}

async function ran<Id extends QueryId>(client: RelateClient, query: Id, params: QueryParams<Id>): Promise<Ran> {
  return { query, params, result: await client.run(query, params, QUERY_TIMEOUT_MS) };
}

export async function loadPortfolio(): Promise<Portfolio> {
  const [{ client, manifest }, catalog] = await Promise.all([portfolioEngine(), bundleFile("catalog.json", PORTFOLIO)]);
  const sites = await ran(client, "portfolio_sites", {});
  const last = sites.result.rows.map((r) => str(r.last_month, "a site's last month")).sort().at(-1);
  if (!last) throw new DataError("invalid", "The portfolio holds no site.");
  const span = window12(last);
  const [energy, outcomes, rules, causes] = await Promise.all([
    ran(client, "portfolio_energy_by_month", { building: null, since: span.since, until: span.until, limit: 500 }),
    ran(client, "portfolio_outcomes", { limit: 100 }),
    ran(client, "portfolio_rule_waste", { limit: 100 }),
    ran(client, "portfolio_repeat_causes", { limit: 100, min_sites: 1 }),
  ]);
  try {
    const { cards, months, peak } = sitesOf(sites.result, energy.result, outcomes.result);
    return {
      manifest,
      sites: cards,
      months,
      peak,
      rules: rulesOf(rules.result),
      causes: causesOf(causes.result),
      statements: statementsOf(catalog),
      runs: { sites, energy, outcomes, rules, causes },
    };
  } catch (cause) {
    throw new DataError("invalid", "The portfolio's rows do not make the screen.", { cause });
  }
}

/** The portfolio for the screen: loading, ready, or the error to show. `retry` loads it again. */
export function usePortfolio(): { read: Read<Portfolio>; retry: () => void } {
  const [attempt, setAttempt] = useState(0);
  const [read, setRead] = useState<Read<Portfolio>>({ phase: "loading" });
  useEffect(() => {
    let live = true;
    loadPortfolio().then(
      (value) => {
        if (live) setRead({ phase: "ready", value });
      },
      (error: unknown) => {
        if (live) setRead({ phase: "error", error: error instanceof Error ? error : new Error(String(error)) });
      },
    );
    return () => {
      live = false;
    };
  }, [attempt]);
  return {
    read,
    retry: () => {
      setRead({ phase: "loading" });
      setAttempt((n) => n + 1);
    },
  };
}
