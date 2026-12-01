/**
 * "Your copy": the browser's own, writable copy of a site's graph, where a person's commands apply
 * (`lib/commands.ts`). The bundle's store stays read-only; this one is written only by `applyCommand`.
 *
 * - **Where:** in the origin-private file system (OPFS), as the Relate store `opfs://copy-<site>` with a record
 *   beside it (`copy-<site>.json`) naming the bundle the copy was made from and the ledger head it started at. The
 *   record is written last when a copy is made and removed first when it is deleted, so a copy with a record is whole.
 * - **A new bundle version:** a visit with the same bundle reopens the copy as it was left. With a new version, a
 *   copy that holds no command applied here is made again from the new bundle (`replaced`); one that holds some is
 *   kept as it is, on the old version, and reports `outdated` until the person resets it (`kept`). A decision is
 *   never dropped without the person asking.
 * - **Fallback:** without OPFS (a private window, an older browser, or another tab holding the copy) the copy lives
 *   in memory for this page only, and its status says so and why.
 * - **Reset** deletes the copy and makes it again from the bundle the page loaded.
 *
 * The worker loads this module on the first request for the copy, so pages that never ask for it never load it.
 */
import { RelateDb } from "@relate/relate-wasm";

import { applyCommand, CommandSet, commandsSince, ledgerHead, siteOf, type ApplyResult, type CommandStatement } from "@/lib/commands";

import { Catalogue } from "./catalogue";
import { countGraph, Engine, prepareStore } from "./engine";
import { CypherError, run, type Database } from "./loader";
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
}

/** The record beside the store. */
export interface CopyRecord {
  format: 1;
  dataset: string;
  base: string;
  /** The ledger's last event when the copy was made; the copy's own commands come after it (-1: no chain yet). */
  head: number;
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

export class YourCopy {
  private readonly shelf: Shelf;
  private readonly source: CopySource;
  private readonly commands: CommandSet;
  private db: Store;
  private record: CopyRecord;
  private catalogue: Catalogue;
  private opened: CopyStatus["opened"];

  private constructor(shelf: Shelf, source: CopySource, made: { db: Store; record: CopyRecord }, opened: CopyStatus["opened"]) {
    this.shelf = shelf;
    this.source = source;
    this.commands = new CommandSet(source.commands);
    this.db = made.db;
    this.record = made.record;
    // Reads are catalogue queries only, guarded as on any writable store (`Engine`'s memory mode).
    this.catalogue = new Catalogue(new Engine(made.db, "memory"), source.catalogue);
    this.opened = opened;
  }

  /** Reopen the copy on `shelf`, or make it from the bundle; see the module comment for what a new version does. */
  static async open(shelf: Shelf, source: CopySource): Promise<YourCopy> {
    const { manifest } = source;
    const record = await shelf.read();
    if (record?.dataset === manifest.id) {
      const db = await shelf.open();
      if (countGraph(db).nodes > 0) {
        if (record.base === manifest.digest) return new YourCopy(shelf, source, { db, record }, "restored");
        if (appliedHere(db, record).length > 0) return new YourCopy(shelf, source, { db, record }, "kept");
        return new YourCopy(shelf, source, await YourCopy.make(shelf, source), "replaced");
      }
    }
    return new YourCopy(shelf, source, await YourCopy.make(shelf, source), "created");
  }

  private static async make(shelf: Shelf, source: CopySource): Promise<{ db: Store; record: CopyRecord }> {
    const { manifest } = source;
    await shelf.clear();
    const db = await shelf.open();
    // A store the shelf could not delete is emptied instead; the schema statements apply again over it.
    if (countGraph(db).nodes > 0) run(db, "MATCH (n) DETACH DELETE n");
    prepareStore(db, manifest.schema, await source.graph(), manifest.types);
    const record: CopyRecord = { format: 1, dataset: manifest.id, base: manifest.digest, head: chainHead(db) };
    await shelf.write(record);
    return { db, record };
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
    };
  }

  /** A catalogue query by id, on the copy. */
  run(query: string, params: Params): Promise<RunResult> {
    return this.catalogue.run(query, params);
  }

  apply(command: unknown): Promise<ApplyResult> {
    const inForce = this.source.catalogue.find((q) => q.id === "agent_feedback_in_force")?.statement;
    return applyCommand(this.db, this.commands, command, { schemaVersion: this.source.manifest.versions.schema, ...(inForce ? { inForce } : {}) });
  }

  /** Delete the copy and make it again from the bundle the page loaded. */
  async reset(): Promise<CopyStatus> {
    const made = await YourCopy.make(this.shelf, this.source);
    this.db = made.db;
    this.record = made.record;
    this.catalogue = new Catalogue(new Engine(made.db, "memory"), this.source.catalogue);
    this.opened = "reset";
    return this.status();
  }

  close() {
    this.shelf.close();
  }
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
