/**
 * "Your copy": the browser's own, writable copy of a site's graph, where a person's commands apply
 * (`lib/commands.ts`). The bundle's store stays read-only; this one is written only by `applyCommand`.
 *
 * - **Where:** in the origin-private file system (OPFS), as the Relate store `opfs://copy-<site>` with a record
 *   beside it (`copy-<site>.json`) naming the bundle the copy was made from and the ledger head it started at. The
 *   record is written last when a copy is made and removed first when it is deleted, so a copy with a record is whole.
 *   It also says whether a command was ever applied to the copy (`changed`), so the page knows before the engine starts
 *   whether the bundle's first view answers as the copy will (`data/first-view.ts`).
 * - **A new bundle version:** a visit with the same bundle reopens the copy as it was left. With a new version, a
 *   copy that holds no command applied here is made again from the new bundle (`replaced`); one that holds some is
 *   kept as it is, on the old version, and reports `outdated` until the person resets it (`kept`). A decision is
 *   never dropped without the person asking.
 * - **Fallback:** without OPFS (a private window, an older browser, or another tab holding the copy) the copy lives
 *   in memory for this page only, and its status says so and why.
 * - **Reset** deletes the copy and makes it again from the bundle the page loaded.
 * - **Search entries load last** (`LATER` in `loader.ts`): a copy is made from the rest of the bundle, so the page is
 *   ready without them, and `loadLater` adds them right after, one statement at a time, so the screens' queries run
 *   between. A reopened copy is checked against the manifest's counts of them: one that lacks them (the page closed
 *   while they loaded) gets them again, and the rest is not made again. A copy kept on an earlier bundle keeps the
 *   entries it has.
 *
 * The worker loads this module on the first request for the copy, so pages that never ask for it never load it.
 */
import { RelateDb } from "@relate/relate-wasm";

import { applyCommand, CommandSet, commandsSince, ledgerHead, siteOf, type ApplyResult, type CommandStatement } from "@/lib/commands";

import { Catalogue } from "./catalogue";
import { countGraph, Engine, prepareStore } from "./engine";
import { CypherError, LATER, loadSteps, run, splitLater, type Database } from "./loader";
import { copyNames } from "./protocol";
import type { CatalogQuery, Graph, Manifest, Params, RunResult } from "./types";

export interface CopyStatus {
  dataset: string;
  /** Kept in OPFS across visits; false when it lives in memory for this page only. */
  persistent: boolean;
  /** Why the copy is in memory only; null when it is persistent. */
  fallbackReason: string | null;
  /** The digest of the bundle the copy was made from. */
  base: string;
  /** The digest of the bundle the page loaded; it differs from `base` only when the copy is `outdated`. */
  bundle: string;
  /** Made from an earlier bundle version and kept because it holds commands applied here. */
  outdated: boolean;
  /** The ids of the commands applied in this browser, oldest first. */
  applied: string[];
  /** What the last open or reset did: reopened as left, made, made again from a new version, kept, or reset. */
  opened: "restored" | "created" | "replaced" | "kept" | "reset";
  /** Whether the copy holds its search entries; until then search waits (`YourCopy.loadLater`). */
  entries: boolean;
}

/** The record beside the store. */
export interface CopyRecord {
  format: 1;
  dataset: string;
  base: string;
  /** The ledger's last event when the copy was made; the copy's own commands come after it (-1: no chain yet). */
  head: number;
  /** Whether a command was applied to the copy since it was made; absent in a record from before it was kept. */
  changed?: boolean;
}

export type Store = Database & { free(): void };

/** Where a copy is kept: OPFS in the worker, or memory. */
export interface Shelf {
  readonly persistent: boolean;
  readonly fallbackReason: string | null;
  read(): Promise<CopyRecord | null>;
  write(record: CopyRecord): Promise<void>;
  /** The store, writable, as it was left; empty when there is none. */
  open(): Promise<Store>;
  /** Close the store if open, then delete the record and the store. */
  clear(): Promise<void>;
  /** Close the store, keeping it. */
  close(): void;
}

/** What a copy is made from: the loaded bundle's manifest, catalogue and command statements, and its graph. */
export interface CopySource {
  manifest: Manifest;
  catalogue: readonly CatalogQuery[];
  commands: readonly CommandStatement[];
  /** Fetched only when the copy is made. */
  graph: () => Promise<Graph>;
}

function parseRecord(text: string): CopyRecord | null {
  try {
    const value = JSON.parse(text) as Partial<CopyRecord>;
    const whole = value.format === 1 && typeof value.dataset === "string" && typeof value.base === "string" && Number.isSafeInteger(value.head);
    return whole ? (value as CopyRecord) : null;
  } catch {
    return null;
  }
}

/** The sync access handle a dedicated worker gets on an OPFS file (absent from the DOM typings the app uses). */
interface SyncHandle {
  write(data: Uint8Array, options: { at: number }): number;
  truncate(size: number): void;
  flush(): void;
  close(): void;
}

const notFound = (err: unknown) => err instanceof DOMException && err.name === "NotFoundError";

async function removeEntry(dir: FileSystemDirectoryHandle, name: string) {
  try {
    await dir.removeEntry(name, { recursive: true });
  } catch (err) {
    if (!notFound(err)) throw err;
  }
}

/** Relate keeps `opfs://<name>` in the directory `relate/<name>` (relate-wasm's `prepareOpfs`). */
async function removeStore(root: FileSystemDirectoryHandle, name: string) {
  let stores: FileSystemDirectoryHandle;
  try {
    stores = await root.getDirectoryHandle("relate");
  } catch (err) {
    if (notFound(err)) return;
    throw err;
  }
  await removeEntry(stores, name);
}

/** The copy in OPFS. Rejects where the browser gives this page no origin-private file system. */
export async function opfsShelf(dataset: string): Promise<Shelf> {
  const root = await navigator.storage.getDirectory();
  const names = copyNames(dataset);
  let store: RelateDb | null = null;
  return {
    persistent: true,
    fallbackReason: null,
    async read() {
      try {
        return parseRecord(await (await (await root.getFileHandle(names.record)).getFile()).text());
      } catch (err) {
        if (notFound(err)) return null;
        throw err;
      }
    },
    async write(record) {
      const file = (await root.getFileHandle(names.record, { create: true })) as FileSystemFileHandle & { createSyncAccessHandle(): Promise<SyncHandle> };
      const handle = await file.createSyncAccessHandle();
      try {
        handle.truncate(0);
        handle.write(new TextEncoder().encode(JSON.stringify(record)), { at: 0 });
        handle.flush();
      } finally {
        handle.close();
      }
    },
    async open() {
      return (store ??= await RelateDb.open(`opfs://${names.store}`));
    },
    async clear() {
      store?.free();
      store = null;
      await removeEntry(root, names.record);
      await removeStore(root, names.store);
    },
    close() {
      store?.free();
      store = null;
    },
  };
}

/** The copy in memory, for this page only. */
export function memoryShelf(reason: string): Shelf {
  let store: RelateDb | null = null;
  let record: CopyRecord | null = null;
  return {
    persistent: false,
    fallbackReason: reason,
    read: () => Promise.resolve(record),
    write: (next) => {
      record = next;
      return Promise.resolve();
    },
    open: () => Promise.resolve((store ??= new RelateDb())),
    clear: () => {
      store?.free();
      store = null;
      record = null;
      return Promise.resolve();
    },
    close: () => {
      store?.free();
      store = null;
    },
  };
}

/** Search entries per statement when they load after the page is ready: a query waiting in the worker waits for one. */
const LATER_BATCH = 250;

/** A copy as made or reopened: its store and record, and the later part when it was split off the graph just fetched. */
interface Made {
  db: Store;
  record: CopyRecord;
  later?: Graph;
}

export class YourCopy {
  private readonly shelf: Shelf;
  private readonly source: CopySource;
  private readonly commands: CommandSet;
  private db: Store;
  private record: CopyRecord;
  private catalogue: Catalogue;
  private opened: CopyStatus["opened"];
  /** The later part waiting to load (null once in, or when it must be fetched again), its load once started, and whether it is in. */
  private later: Graph | null;
  private loadingLater: Promise<void> | null = null;
  private laterIn: boolean;
  /** Counts the copies made here: a later load started for one copy stops when a reset makes another. */
  private generation = 0;

  private constructor(shelf: Shelf, source: CopySource, made: Made, opened: CopyStatus["opened"]) {
    this.shelf = shelf;
    this.source = source;
    this.commands = new CommandSet(source.commands);
    this.db = made.db;
    this.record = made.record;
    // Reads are catalogue queries only, guarded as on any writable store (`Engine`'s memory mode).
    this.catalogue = new Catalogue(new Engine(made.db, "memory"), source.catalogue);
    this.opened = opened;
    this.later = made.later ?? null;
    // Reopened as left: only a copy of this bundle that lacks its entries loads them; a kept copy keeps its own.
    this.laterIn = !made.later && (opened === "kept" || holdsLater(made.db, source.manifest));
    if (this.laterIn) this.loadingLater = Promise.resolve();
  }

  /** Reopen the copy on `shelf`, or make it from the bundle; see the module comment for what a new version does. */
  static async open(shelf: Shelf, source: CopySource): Promise<YourCopy> {
    const { manifest } = source;
    const record = await shelf.read();
    if (record?.dataset === manifest.id) {
      const db = await shelf.open();
      if (holdsAny(db)) {
        if (record.changed === undefined) {
          // A record from before `changed` was kept says it now, for the next visit's first view.
          record.changed = appliedHere(db, record).length > 0;
          await shelf.write(record);
        }
        if (record.base === manifest.digest) return new YourCopy(shelf, source, { db, record }, "restored");
        if (record.changed) return new YourCopy(shelf, source, { db, record }, "kept");
        return new YourCopy(shelf, source, await YourCopy.make(shelf, source), "replaced");
      }
    }
    return new YourCopy(shelf, source, await YourCopy.make(shelf, source), "created");
  }

  /** Make the copy from the bundle without its later part, which is returned to load after (`loadLater`). */
  private static async make(shelf: Shelf, source: CopySource): Promise<Made> {
    const { manifest } = source;
    await shelf.clear();
    const db = await shelf.open();
    // A store the shelf could not delete is emptied instead; the schema statements apply again over it.
    if (countGraph(db).nodes > 0) run(db, "MATCH (n) DETACH DELETE n");
    const { first, later } = splitLater(await source.graph());
    prepareStore(db, manifest.schema, first, manifest.types);
    const record: CopyRecord = { format: 1, dataset: manifest.id, base: manifest.digest, head: chainHead(db), changed: false };
    await shelf.write(record);
    return { db, record, later };
  }

  /**
   * Load the later part (the search entries) into the copy if it lacks it, each statement through `turn`, the worker's
   * queue, so the queries sent meanwhile run between them. Resolves once it is in; one load for every call.
   */
  loadLater(turn: (task: () => void) => Promise<void>): Promise<void> {
    return (this.loadingLater ??= this.fillLater(turn));
  }

  private async fillLater(turn: (task: () => void) => Promise<void>): Promise<void> {
    const generation = this.generation;
    const later = this.later ?? splitLater(await this.source.graph()).later;
    const steps = [
      // Entries left by a load the page cut short go first; the load starts again from none.
      { statement: `MATCH (e:${LATER.label}) DETACH DELETE e` },
      ...loadSteps(later, this.source.manifest.types, { ends: LATER.ends, batch: LATER_BATCH }),
    ];
    for (const step of steps) {
      await turn(() => {
        if (generation === this.generation) run(this.db, step.statement, step.params);
      });
    }
    if (generation === this.generation) {
      this.later = null;
      this.laterIn = true;
    }
  }

  status(): CopyStatus {
    const { manifest } = this.source;
    return {
      dataset: manifest.id,
      persistent: this.shelf.persistent,
      fallbackReason: this.shelf.fallbackReason,
      base: this.record.base,
      bundle: manifest.digest,
      outdated: this.record.base !== manifest.digest,
      applied: appliedHere(this.db, this.record),
      opened: this.opened,
      entries: this.laterIn,
    };
  }

  /** A catalogue query by id, on the copy; with `profile`, with what PROFILE counted. */
  run(query: string, params: Params, profile = false): Promise<RunResult> {
    return this.catalogue.run(query, params, profile);
  }

  async apply(command: unknown): Promise<ApplyResult> {
    const inForce = this.source.catalogue.find((q) => q.id === "agent_feedback_in_force")?.statement;
    const result = await applyCommand(this.db, this.commands, command, { schemaVersion: this.source.manifest.versions.schema, ...(inForce ? { inForce } : {}) });
    // The first change: from now on the bundle's first view no longer answers for this copy.
    if (result.status === "applied" && !this.record.changed) {
      this.record = { ...this.record, changed: true };
      await this.shelf.write(this.record);
    }
    return result;
  }

  /** Delete the copy and make it again from the bundle the page loaded; its search entries load again after. */
  async reset(): Promise<CopyStatus> {
    this.generation += 1;
    const made = await YourCopy.make(this.shelf, this.source);
    this.db = made.db;
    this.record = made.record;
    this.later = made.later ?? null;
    this.loadingLater = null;
    this.laterIn = false;
    this.catalogue = new Catalogue(new Engine(made.db, "memory"), this.source.catalogue);
    this.opened = "reset";
    return this.status();
  }

  close() {
    this.shelf.close();
  }
}

/** Whether the store holds any node: one read, where counting every node and relationship takes a pass over each. */
function holdsAny(db: Database): boolean {
  return run(db, "MATCH (n) RETURN 1 AS any LIMIT 1").rows.length > 0;
}

/** Whether the copy holds the bundle's later part whole: as many search entries and their links as the manifest counts. */
function holdsLater(db: Database, manifest: Manifest): boolean {
  // One pass over the entries; a COUNT {} beside count(e) would be a grouping key, run again for every entry.
  const statement = `MATCH (e:${LATER.label}) OPTIONAL MATCH (e)-[l:${LATER.type}]->() RETURN count(DISTINCT e) AS entries, count(l) AS links`;
  const row = run(db, statement).rows[0];
  const { labels, types } = manifest.counts;
  return Number(row?.entries) === (labels[LATER.label] ?? 0) && Number(row?.links) === (types[LATER.type] ?? 0);
}

/** The site whose chain the ledger extends, or null in a graph without exactly one (it can hold no command). */
function soleSite(db: Database): string | null {
  try {
    return siteOf(db);
  } catch (err) {
    if (err instanceof CypherError) throw err;
    return null;
  }
}

/** The seq of the site's last ledger event; -1 before its genesis. */
function chainHead(db: Database): number {
  const site = soleSite(db);
  return site === null ? -1 : (ledgerHead(db, site)?.seq ?? -1);
}

function appliedHere(db: Database, record: CopyRecord): string[] {
  const site = soleSite(db);
  return site === null ? [] : commandsSince(db, site, record.head);
}
