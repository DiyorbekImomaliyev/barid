/**
 * "Your copy", for the views: a person's decisions, applied to the browser's own copy of the site's graph with the
 * statements Python uses and recorded in its ledger (`lib/commands.ts`, `relate/opfs.ts`).
 *
 *   const copy = await openYourCopy();            // starts the copy's worker on first use; opens the copy or makes it
 *   copy.status.persistent                        // false: in memory for this page only (`copyNote` says so, and why)
 *   await copy.decisions()                        // the decision in force on each card; `here` when made in this browser
 *   await copy.apply(newCommand("approve", card, {}))   // applied, replayed or refused (with the reason)
 *   await copy.undo(card, "Wrong unit")           // withdraws the approval in force on the card
 *   await copy.reset()                            // back to the bundle: every decision made here is gone
 *   await copy.run("agent_inbox", { building: null, limit: 50 })   // any catalogue read, on the copy
 *   await copy.searchReady()                      // the search entries are in: they load after the first screen is ready
 *
 * `useYourCopy()` gives a view the same as state, and opens the copy when first used. Label what is read from the
 * copy with `COPY_LABEL`. This module and the copy load only when a view asks for them.
 *
 * Screens read through `readCopy(site)`: while the copy opens, a run the bundle's first view answers is answered at once
 * from it (`data/first-view.ts`), when that is safe; every other run, and every run once the copy is open, is the
 * copy's. When the copy opens it runs each answer shown again and compares the digests: the same, the state says
 * `confirmed` (and `#root` carries `data-copy="confirmed"`); not the same, a console warning names the query and the
 * screens read again from the copy.
 */
import { useEffect, useSyncExternalStore } from "react";

import type { CardState, Command, DecisionRecord } from "@/data/contract";
import { answerRun, firstView, runKey, type FirstViewAnswer } from "@/data/first-view";
import { HOTEL_SITE } from "@/data/hotel";
import { currentRole, currentSite, type Role } from "@/data/prefs";
import { ENGINE_TIMEOUT_MS, QUERY_TIMEOUT_MS, SITE } from "@/data/source-wasm";
import { whenScreenReady } from "@/scene/start";
import type { ApplyResult } from "@/lib/commands";
import type { QueryId, QueryParams } from "@/relate/catalogue";
import type { RelateClient } from "@/relate/client";
import type { CopyStatus } from "@/relate/opfs";
import { copyNames } from "@/relate/protocol";
import type { Manifest, RunResult } from "@/relate/types";

export type { ApplyResult, CopyStatus };

/** The label on everything read from the copy: it is this browser's, not the site's committed ledger. */
export const COPY_LABEL = "Your copy: not the committed ledger";

/** One plain sentence on where the copy is kept, for under the label. */
export function copyNote(status: CopyStatus): string {
  if (status.outdated) {
    const n = status.applied.length;
    return `Made from an earlier version of Barid's data. It keeps the ${String(n)} ${n === 1 ? "change" : "changes"} you made here until you reset it to the new version.`;
  }
  if (!status.persistent) return "Kept in memory only, because this browser cannot store it for this page: it is gone when the page closes.";
  return "Kept in this browser only. Reset returns it to Barid's data.";
}

/** The decision in force on a card (the head of its SUPERSEDES chain), and whether it was made in this browser. */
export interface DecisionInForce {
  card: string;
  state: CardState;
  decision: DecisionRecord;
  here: boolean;
}

export interface YourCopy {
  readonly status: CopyStatus;
  decisions(): Promise<DecisionInForce[]>;
  apply(command: Command): Promise<ApplyResult>;
  /** Undo an approval: a withdraw command for the card, as the role being viewed as. */
  undo(card: string, reason: string, role?: Role): Promise<ApplyResult>;
  reset(): Promise<CopyStatus>;
  run<Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<RunResult>;
  /**
   * Resolves once the copy holds the search entries. The copy is made without them so the first screen is ready
   * sooner; they load when the screen is ready and the page idle, or at once when a search asks first.
   */
  searchReady(): Promise<void>;
  /** The same run, with what Relate's PROFILE counted (db hits, relationships walked). */
  profile<Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<RunResult>;
}

/** The contract's role for each "View as" role. */
const ROLES: Record<Role, string> = { fm: "facility-manager", em: "energy-manager", ce: "chief-engineer", auditor: "auditor" };

/** The command shape whose kinds include `K` (a note, an expectation and a confirmation share one). */
type CommandOf<K extends Command["kind"]> = Command extends infer C ? (C extends { kind: infer Kinds } ? (K extends Kinds ? C : never) : never) : never;
type Fields<K extends Command["kind"]> = Omit<CommandOf<K>, "id" | "kind" | "target" | "role" | "at">;

/** An instant as the contract writes it: seconds, UTC. */
export function instant(date: Date): string {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

/** A command with a new id, the role being viewed as and the time now; `fields` are what its kind adds. */
export function newCommand<K extends Command["kind"]>(kind: K, target: string, fields: Fields<K>, role: Role = currentRole()): CommandOf<K> {
  return { ...fields, id: `web-${crypto.randomUUID()}`, kind, target, role: ROLES[role], at: instant(new Date()) } as unknown as CommandOf<K>;
}

const INBOX = { building: null, limit: 500 } as const;

class OpenCopy implements YourCopy {
  status: CopyStatus;
  private readonly client: RelateClient;
  private readonly host: Host;
  private entries: Promise<void> | null = null;

  constructor(host: Host, client: RelateClient, status: CopyStatus) {
    this.host = host;
    this.client = client;
    this.status = status;
  }

  async decisions(): Promise<DecisionInForce[]> {
    const { rows } = await this.run("agent_inbox", INBOX);
    const here = new Set(this.status.applied);
    return rows.flatMap((row) => {
      const decision = row.decision as DecisionRecord | null;
      return decision ? [{ card: row.id as string, state: row.state as CardState, decision, here: here.has(decision.command_id) }] : [];
    });
  }

  /**
   * The worker answers one request at a time, and the search entries load as one request with no time limit. A run sent
   * while they load would wait behind them with its own limit already counting, and a load longer than that limit would
   * stop the worker. So a request waits for the load to finish before it is sent, and its limit counts its own time.
   */
  private async afterEntries(): Promise<void> {
    if (this.entries && !this.status.entries) await this.entries.catch(() => undefined);
  }

  async apply(command: Command): Promise<ApplyResult> {
    await this.afterEntries();
    const { result, status } = await this.client.applyToCopy(command, QUERY_TIMEOUT_MS);
    this.status = status;
    await publish(this.host, this);
    return result;
  }

  undo(card: string, reason: string, role?: Role): Promise<ApplyResult> {
    return this.apply(newCommand("withdraw", card, { reason }, role));
  }

  async reset(): Promise<CopyStatus> {
    await this.afterEntries();
    this.status = await this.client.resetCopy(() => undefined, ENGINE_TIMEOUT_MS);
    // A copy made again loads its search entries again.
    this.entries = null;
    set(this.host, { search: "preparing" });
    await publish(this.host, this);
    whenScreenReady(() => void this.searchReady().catch(() => undefined));
    return this.status;
  }

  async run<Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<RunResult> {
    await this.afterEntries();
    return this.client.runOnCopy(id, params, QUERY_TIMEOUT_MS);
  }

  searchReady(): Promise<void> {
    if (this.status.entries) return Promise.resolve();
    const loading = (this.entries ??= this.client.loadLaterOnCopy().then(() => {
      // A load that finishes after a reset made the copy again spoke for the copy that is gone: wait for the new one's.
      if (this.entries !== loading) return this.searchReady();
      this.status = { ...this.status, entries: true };
      set(this.host, { search: "ready" });
    }));
    // A failed load is tried again by the next search.
    loading.catch(() => {
      if (this.entries === loading) this.entries = null;
    });
    return loading;
  }

  async profile<Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<RunResult> {
    await this.afterEntries();
    return this.client.runOnCopy(id, params, QUERY_TIMEOUT_MS, true);
  }
}

// --- One copy per site and page, and its state for the views --------------------------------------

export interface CopyState {
  phase: "closed" | "opening" | "open" | "failed";
  status: CopyStatus | null;
  decisions: readonly DecisionInForce[];
  error: Error | null;
  /** Whether search can answer: the copy's search entries load after its first screen is ready. */
  search: "preparing" | "ready";
  /** Whether a screen can read now: the copy is open, or the bundle's first view answers until it is. */
  readable: boolean;
  /** Whether the open copy has run every first-view answer shown and found the same rows. */
  confirmed: boolean;
}

/** What one site's copy keeps on the page: its state for the views, the opening in flight and its worker. */
interface Host {
  site: string;
  state: CopyState;
  listeners: Set<() => void>;
  opening: Promise<OpenCopy> | null;
  client: RelateClient | null;
  /** The site's first-view answers when they may be used, and those shown before the copy opened. */
  view: ReadonlyMap<string, FirstViewAnswer> | null;
  shown: Map<string, FirstViewAnswer>;
}

const hosts = new Map<string, Host>();

function hostOf(site: string): Host {
  let host = hosts.get(site);
  if (!host) {
    const state: CopyState = { phase: "closed", status: null, decisions: [], error: null, search: "preparing", readable: false, confirmed: false };
    host = { site, state, listeners: new Set(), opening: null, client: null, view: null, shown: new Map() };
    hosts.set(site, host);
  }
  return host;
}

function set(host: Host, next: Partial<CopyState>) {
  host.state = { ...host.state, ...next };
  for (const listener of host.listeners) listener();
}

async function publish(host: Host, copy: OpenCopy) {
  set(host, { phase: "open", status: copy.status, decisions: await copy.decisions(), error: null, readable: true });
}

/**
 * Run each first-view answer shown on the copy, before it is handed out and so before any command can change it, and
 * compare the digests: whether any differs. A difference should not happen (a test runs every answer on each bundle);
 * if it does, a warning names the query.
 */
async function differs(host: Host, copy: OpenCopy): Promise<boolean> {
  const shown = [...host.shown.values()];
  host.shown.clear();
  let differs = false;
  for (const answer of shown) {
    const live = await copy.run(answer.query as QueryId, answer.params);
    if (live.digest !== answer.digest) {
      differs = true;
      console.warn(`Barid: the first view of ${answer.query} is not what your copy returns; the screens read your copy again.`);
    }
  }
  return differs;
}

/** The copy is open and has confirmed what the screens showed; if it differed, they read it again. */
async function confirmed(host: Host, different: boolean) {
  set(host, { confirmed: true });
  const root = document.getElementById("root");
  if (root) root.dataset.copy = "confirmed";
  if (different) (await import("@/data/use-data")).retryData();
}

async function connect(host: Host): Promise<OpenCopy> {
  const base = new URL(`data/${host.site}/`, document.baseURI).href;
  const response = await fetch(new URL("manifest.json", base));
  if (!response.ok) throw new Error(`Barid could not load the building graph (HTTP ${String(response.status)}).`);
  const manifest = (await response.json()) as Manifest;
  const { RelateClient } = await import("@/relate/client");
  host.client?.dispose();
  host.client = new RelateClient();
  const copy = new OpenCopy(host, host.client, await host.client.openCopy(manifest, base, () => undefined, ENGINE_TIMEOUT_MS));
  set(host, { search: copy.status.entries ? "ready" : "preparing" });
  const different = await differs(host, copy);
  await publish(host, copy);
  void confirmed(host, different);
  // The search entries load once the first screen is drawn, so they never hold it up; a search asks for them sooner.
  whenScreenReady(() => void copy.searchReady().catch(() => undefined));
  return copy;
}

/** The page's copy of a site's graph (the campus's unless told otherwise): opened on the first call, and again if its worker has stopped since. */
export function openYourCopy(site: string = SITE): Promise<YourCopy> {
  const host = hostOf(site);
  if (host.opening && host.client && !host.client.alive) host.opening = null;
  if (!host.opening) {
    set(host, { phase: "opening", error: null });
    const attempt = connect(host);
    host.opening = attempt;
    attempt.catch((error: unknown) => {
      if (host.opening === attempt) host.opening = null;
      set(host, { phase: "failed", error: error instanceof Error ? error : new Error(String(error)) });
    });
  }
  return host.opening;
}

/** What a screen reads a site's graph through: a catalogue run by id. */
export interface CopyReader {
  run<Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<RunResult>;
}

/**
 * A reader of a site's graph (the campus's unless told otherwise), ready as soon as the bundle's first view may answer
 * or else once the copy is open; it starts both. A run it makes is marked `barid:run` for the browser tests that keep
 * the first view's list whole.
 */
export function readCopy(site: string = SITE): Promise<CopyReader> {
  const host = hostOf(site);
  const opening = openYourCopy(site);
  const reader: CopyReader = { run: (id, params) => runOn(host, id, params) };
  return firstViewOf(host).then((view) => (view && host.state.phase !== "open" ? reader : opening.then(() => reader)));
}

function runOn<Id extends QueryId>(host: Host, id: Id, params: QueryParams<Id>): Promise<RunResult> {
  performance.mark("barid:run", { detail: { site: host.site, query: id, params } });
  if (host.view && host.state.phase !== "open") {
    const key = runKey(id, params);
    const answer = host.view.get(key);
    if (answer) {
      host.shown.set(key, answer);
      return Promise.resolve(answerRun(answer));
    }
  }
  return openYourCopy(host.site).then((copy) => copy.run(id, params));
}

/** The site's first view, once read; a screen may read from it while the copy opens. */
function firstViewOf(host: Host): Promise<ReadonlyMap<string, FirstViewAnswer> | null> {
  return firstView(host.site).then((view) => {
    if (view && !host.view && host.state.phase !== "open") {
      host.view = view;
      set(host, { readable: true });
    }
    return host.view;
  });
}

/** Start the copy of the site the route is on, and read its first view, before the screen's code asks. */
export function startCopy(site: string): void {
  void readCopy(site).catch(() => undefined);
}

/** The routes whose screens read a site's copy (see `queries/first-view.json`); Settings, Help and the others read none. */
const READS_A_COPY = /^\/(?:today|findings|tonight|explore|savings|audit)?(?:\/|$)/;

/**
 * Start the copy of the site a hash route is on, before the route's code has loaded: the shell's rule (`?site=` names
 * it; Tonight is the hotel's, Today and the findings the campus's; any other page keeps the site in force).
 */
export function startForRoute(hash: string): void {
  const url = new URL(hash.replace(/^#/, "") || "/", "https://barid.invalid");
  if (!READS_A_COPY.test(url.pathname)) return;
  const param = url.searchParams.get("site");
  const named = param === "hotel" || param === "campus" ? param : null;
  const site = named ?? (url.pathname.startsWith("/tonight") ? "hotel" : /^\/(today|findings)/.test(url.pathname) ? "campus" : currentSite());
  startCopy(site === "hotel" ? HOTEL_SITE : SITE);
}

/** Settings, "Your copy": forget the decisions made in this browser, if it holds a copy. A failure lands in `error`. */
export async function forgetYourCopy(site: string = SITE): Promise<void> {
  const host = hostOf(site);
  try {
    if (host.opening || (await storedCopy(site))) await (await openYourCopy(site)).reset();
  } catch (error) {
    set(host, { error: error instanceof Error ? error : new Error(String(error)) });
  }
}

async function storedCopy(site: string): Promise<boolean> {
  try {
    await (await navigator.storage.getDirectory()).getFileHandle(copyNames(site).record);
    return true;
  } catch {
    return false;
  }
}

/** A site's copy as state (the campus's unless told otherwise): opened on first use. */
export function useYourCopy(site: string = SITE): CopyState {
  const host = hostOf(site);
  const snapshot = useSyncExternalStore(
    (listener) => {
      host.listeners.add(listener);
      return () => host.listeners.delete(listener);
    },
    () => host.state,
  );
  useEffect(() => {
    if (host.state.phase === "closed") startCopy(site);
  }, [host, site]);
  return snapshot;
}
