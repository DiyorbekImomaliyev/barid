/**
 * The Relate worker: owns the WASM engine so loading and queries never block the page.
 *
 * Loading strategy:
 *
 * 1. Load the bundle into a durable OPFS store (`opfs://barid-<id>-<digest>`), then free it
 *    and reopen it with `readOnly`. From then on Relate itself refuses every write, which is
 *    the browser twin of `relate serve --read-only`. A later visit with the same bundle
 *    digest reopens that store directly and skips the load.
 * 2. If OPFS is unavailable (a private window, or another tab holding the store), load into
 *    an in-memory store and guard it in `Engine` instead.
 *
 * Screens read through the bundle's catalogue: a `run` names a query id and its typed
 * parameters (`catalogue.ts`), and gets rows, their digest and the time taken.
 *
 * "Your copy" (`opfs.ts`) is a second, writable store of the same graph, loaded with that module
 * on the first `copy-*` request. A person's command is its only write (`lib/commands.ts`); text
 * statements never reach it. It is made without its search entries; `copy-later` loads them
 * after, one statement per turn of the copy's queue, so the screens' reads run between.
 */
import init, { RelateDb } from "@relate/relate-wasm";
import { isWasmTrap } from "@relate/relate-wasm/trap.js";
import wasmUrl from "@relate/relate-wasm/relate_bg.wasm?url";

import type { CommandStatement } from "@/lib/commands";

import { Catalogue } from "./catalogue";
import { countGraph, Engine, prepareStore } from "./engine";
import { CypherError, parseJsonl, run } from "./loader";
import type { CopyStatus, Shelf, YourCopy } from "./opfs";
import type { WorkerFailure, WorkerRequest, WorkerResponse } from "./protocol";
import type { CatalogQuery, EngineInfo, Graph, GraphNode, GraphRel, LoadPhase, Manifest } from "./types";

/** The parts of the dedicated worker scope used here (the app compiles against the DOM lib). */
interface WorkerScope {
  postMessage(message: WorkerResponse): void;
  onmessage: ((event: MessageEvent<WorkerRequest>) => void) | null;
}

const scope = self as unknown as WorkerScope;
let engine: Engine | null = null;
let catalogue: Catalogue | null = null;
let ready: Promise<unknown> | null = null;

/** A bundle file the worker could not fetch: the page reports it as unreachable, not as bad data. */
class FetchError extends Error {
  constructor(message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "FetchError";
  }
}

function post(message: WorkerResponse) {
  scope.postMessage(message);
}

function progress(id: number, phase: LoadPhase, done = 0, total = 0) {
  post({ kind: "progress", id, progress: { phase, done, total } });
}

function failure(err: unknown): WorkerFailure {
  const error = err instanceof Error ? err : new Error(String(err));
  return {
    message: error.message,
    name: error.name,
    trap: isWasmTrap(err),
    ...(err instanceof CypherError ? { statement: err.statement } : {}),
  };
}

async function fetchText(url: URL): Promise<string> {
  let response: Response;
  try {
    response = await fetch(url);
  } catch (cause) {
    throw new FetchError(`Could not fetch ${url.pathname}.`, { cause });
  }
  if (!response.ok) throw new FetchError(`Could not fetch ${url.pathname} (HTTP ${String(response.status)}).`);
  return response.text();
}

async function fetchCatalogue(manifest: Manifest, base: string): Promise<CatalogQuery[]> {
  return (JSON.parse(await fetchText(new URL(manifest.files.catalog, base))) as { queries: CatalogQuery[] }).queries;
}

async function fetchGraph(id: number, manifest: Manifest, base: string): Promise<Graph> {
  progress(id, "download", 0, 2);
  let done = 0;
  const step = <T>(value: T) => {
    done += 1;
    progress(id, "download", done, 2);
    return value;
  };
  const [nodes, rels] = await Promise.all([
    fetchText(new URL(manifest.files.nodes, base)).then((t) => step(parseJsonl<GraphNode>(t))),
    fetchText(new URL(manifest.files.relationships, base)).then((t) => step(parseJsonl<GraphRel>(t))),
  ]);
  return { nodes, rels };
}

/** OPFS names allow 1-64 characters from [A-Za-z0-9_-]. */
function storeName(manifest: Manifest): string {
  const id = manifest.id.replace(/[^A-Za-z0-9_-]/g, "-").slice(0, 40);
  return `barid-${id}-${manifest.digest.replace(/^sha256:/, "").slice(0, 12)}`;
}

/** Remove stores left by earlier bundles of the same dataset; best effort. */
async function pruneStores(keep: string) {
  try {
    // Relate keeps `opfs://<name>` in the directory `relate/<name>`.
    const stores = await (await navigator.storage.getDirectory()).getDirectoryHandle("relate");
    const prefix = keep.slice(0, keep.lastIndexOf("-") + 1);
    for await (const name of stores.keys()) {
      if (name.startsWith(prefix) && name !== keep) await stores.removeEntry(name, { recursive: true });
    }
  } catch {
    // Storage cleanup never blocks loading.
  }
}

function matches(db: RelateDb, manifest: Manifest): boolean {
  const counts = countGraph(db);
  return counts.nodes === manifest.counts.nodes && counts.relationships === manifest.counts.relationships;
}

/** The store from an earlier visit, opened read-only, or null on a first visit. */
async function openExisting(name: string): Promise<RelateDb | null> {
  try {
    return await RelateDb.open(name, true);
  } catch (err) {
    if (isWasmTrap(err)) throw err;
    return null;
  }
}

async function openDurable(id: number, manifest: Manifest, base: string): Promise<{ db: RelateDb; restored: boolean; loadMs: number }> {
  const name = `opfs://${storeName(manifest)}`;
  const existing = await openExisting(name);
  if (existing && matches(existing, manifest)) return { db: existing, restored: true, loadMs: 0 };
  existing?.free();

  const graph = await fetchGraph(id, manifest, base);
  const writable = await RelateDb.open(name);
  run(writable, "MATCH (n) DETACH DELETE n");
  progress(id, "schema");
  const loaded = prepareStore(writable, manifest.schema, graph, manifest.types, (done, total) => {
    progress(id, "load", done, total);
  });
  progress(id, "seal");
  writable.free();
  const sealed = await RelateDb.open(name, true);
  if (!matches(sealed, manifest)) {
    sealed.free();
    throw new Error("The browser copy does not match the bundle after loading.");
  }
  void pruneStores(storeName(manifest));
  return { db: sealed, restored: false, loadMs: loaded.ms };
}

async function openMemory(id: number, manifest: Manifest, base: string): Promise<{ engine: Engine; loadMs: number }> {
  const graph = await fetchGraph(id, manifest, base);
  let db = new RelateDb();
  const load = (report: boolean) =>
    prepareStore(db, manifest.schema, graph, manifest.types, (done, total) => {
      if (report) progress(id, "load", done, total);
    });
  progress(id, "schema");
  const loaded = load(true);
  const restore = () => {
    db.free();
    db = new RelateDb();
    load(false);
  };
  return { engine: new Engine({ execute: (q, p) => db.execute(q, p) }, "memory", restore), loadMs: loaded.ms };
}

async function open(id: number, manifest: Manifest, base: string): Promise<EngineInfo> {
  const started = performance.now();
  progress(id, "engine");
  const queries = fetchCatalogue(manifest, base);
  // A failed fetch is read below, after the engine starts; until then it is not an unhandled rejection.
  queries.catch(() => undefined);
  ready ??= init({ module_or_path: wasmUrl });
  await ready;

  let info: Pick<EngineInfo, "mode" | "restored" | "loadMs" | "fallbackReason">;
  try {
    const durable = await openDurable(id, manifest, base);
    engine = new Engine(durable.db, "opfs");
    info = { mode: "opfs", restored: durable.restored, loadMs: durable.loadMs, fallbackReason: null };
  } catch (err) {
    if (isWasmTrap(err) || err instanceof FetchError) throw err;
    const reason = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
    console.warn(`Barid: browser storage (OPFS) unavailable, using an in-memory store. ${reason}`);
    const memory = await openMemory(id, manifest, base);
    engine = memory.engine;
    info = { mode: "memory", restored: false, loadMs: memory.loadMs, fallbackReason: reason };
  }

  catalogue = new Catalogue(engine, await queries);
  const counts = engine.query("MATCH (n) WITH count(n) AS nodes OPTIONAL MATCH ()-[r]->() RETURN nodes, count(r) AS relationships").rows[0];
  progress(id, "ready", 1, 1);
  return {
    ...info,
    nodes: Number(counts?.nodes ?? 0),
    relationships: Number(counts?.relationships ?? 0),
    totalMs: performance.now() - started,
    engine: `Relate ${__RELATE_WASM_VERSION__}`,
  };
}

// --- Your copy ----------------------------------------------------------------------------------

let copy: YourCopy | null = null;
/** The copy request being served, so a download while the copy is made reports to it. */
let copyRequest = 0;
let copyQueue: Promise<unknown> = Promise.resolve();

/** Copy requests run one at a time: a command reads the ledger's head, then appends after it. */
function serial<T>(id: number, task: () => Promise<T>): Promise<T> {
  const next = copyQueue.then(() => {
    copyRequest = id;
    return task();
  });
  copyQueue = next.catch(() => undefined);
  return next;
}

function requireCopy(): YourCopy {
  if (!copy) throw new Error("Your copy is not open yet.");
  return copy;
}

async function fetchCommands(manifest: Manifest, base: string): Promise<CommandStatement[]> {
  const file = (manifest.files as Manifest["files"] & { commands?: string }).commands;
  if (!file) throw new Error("This bundle carries no command statements (commands.json), so it cannot make your copy.");
  return (JSON.parse(await fetchText(new URL(file, base))) as { commands: CommandStatement[] }).commands;
}

async function openCopy(id: number, manifest: Manifest, base: string): Promise<CopyStatus> {
  progress(id, "engine");
  ready ??= init({ module_or_path: wasmUrl });
  const [{ YourCopy, opfsShelf, memoryShelf }, queries, commands] = await Promise.all([
    import("./opfs"),
    fetchCatalogue(manifest, base),
    fetchCommands(manifest, base),
    ready,
  ]);
  copy?.close();
  copy = null;
  const source = { manifest, catalogue: queries, commands, graph: () => fetchGraph(copyRequest, manifest, base) };
  let shelf: Shelf | null = null;
  try {
    shelf = await opfsShelf(manifest.id);
    copy = await YourCopy.open(shelf, source);
  } catch (err) {
    if (isWasmTrap(err) || err instanceof FetchError) throw err;
    shelf?.close();
    const reason = err instanceof Error ? `${err.name}: ${err.message}` : String(err);
    copy = await YourCopy.open(memoryShelf(reason), source);
  }
  progress(id, "ready", 1, 1);
  return copy.status();
}

async function handleCopy(request: Extract<WorkerRequest, { kind: `copy-${string}` }>) {
  const { id } = request;
  switch (request.kind) {
    case "copy-open":
      post({ kind: "copied", id, status: await serial(id, () => openCopy(id, request.manifest, request.base)) });
      return;
    case "copy-run":
      post({ kind: "ran", id, result: await serial(id, () => requireCopy().run(request.query, request.params, request.profile === true)) });
      return;
    case "copy-apply": {
      const applied = await serial(id, async () => {
        const open = requireCopy();
        const result = await open.apply(request.command);
        return { result, status: open.status() };
      });
      post({ kind: "applied", id, ...applied });
      return;
    }
    case "copy-reset":
      post({ kind: "copied", id, status: await serial(id, () => requireCopy().reset()) });
      return;
    case "copy-later":
      // Not one task on the queue but one per statement: a read sent meanwhile waits for one statement only.
      await requireCopy().loadLater((task) =>
        serial(id, () => {
          task();
          return Promise.resolve();
        }),
      );
      post({ kind: "later", id });
  }
}

async function handle(request: WorkerRequest) {
  try {
    switch (request.kind) {
      case "copy-open":
      case "copy-run":
      case "copy-apply":
      case "copy-reset":
      case "copy-later":
        await handleCopy(request);
        return;
      case "open":
        post({ kind: "opened", id: request.id, info: await open(request.id, request.manifest, request.base) });
        return;
      case "run":
        if (!catalogue) throw new Error("The store is not loaded yet.");
        post({ kind: "ran", id: request.id, result: await catalogue.run(request.query, request.params) });
        return;
      case "query":
        if (!engine) throw new Error("The store is not loaded yet.");
        post({ kind: "result", id: request.id, result: engine.query(request.statement, request.params) });
    }
  } catch (err) {
    post({ kind: "error", id: request.id, error: failure(err) });
  }
}

scope.onmessage = ({ data }) => void handle(data);
