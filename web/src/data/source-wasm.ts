import { bundleFile, SITE } from "@/data/fields/bundle";
import type { FieldReader } from "@/data/fields/compose";
import { EXPLORE_READ } from "@/data/fields/explore";
import { FIELDS, type FieldRegistry } from "@/data/fields/registry";
import { DataError, LOAD_TIMEOUT_MS, unreachableText, type Dataset, type DatasetField } from "@/data/source";
import type { QueryId, QueryParams } from "@/relate/catalogue";
import type { Manifest, Params, RunResult } from "@/relate/types";

/**
 * The Relate source: Dataset fields read from the bundle's catalogue queries, run by Relate WASM in a worker over the
 * site's exported graph (`public/data/<site>/`). The engine starts on the first query, after the first paint; this
 * module's engine half, the worker and the `.wasm` binary load as their own files, outside the initial JS.
 */

export { SITE };

/** Starting the engine and loading the bundle, including the engine's 2.6 MB download on a cold cache. */
export const ENGINE_TIMEOUT_MS = 20_000;

/** A catalogue query answers in milliseconds; one that has not answered by now has hung the engine. */
export const QUERY_TIMEOUT_MS = 5_000;

/**
 * A field one catalogue query serves: the query, its parameters, and the rows shaped into the field, joined with the
 * bundle file `with` names (the manifest, say) when the field also reads what the export wrote beside the graph.
 */
export type FieldQuery<K extends DatasetField> = {
  [Id in QueryId]: { query: Id; params: QueryParams<Id>; with?: string; shape: (result: RunResult, file: unknown) => Dataset[K] };
}[QueryId];

export type FieldQueries = { [K in DatasetField]?: FieldQuery<K> };

/** The fields the catalogue serves, each under the query its registry entry names. */
export const READ: FieldQueries = { ...EXPLORE_READ };

/** A started engine, as the session uses it. `RelateClient` is one. */
export interface Connection {
  readonly alive: boolean;
  run(query: string, params: Params, timeoutMs?: number): Promise<RunResult>;
}

/** Resolves once the page has painted a frame, so the engine never competes with the first paint. */
function afterFirstPaint(): Promise<void> {
  // A hidden tab paints nothing and runs no animation frames; there is nothing to wait for.
  if (document.visibilityState === "hidden") return Promise.resolve();
  return new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 0)));
}

/**
 * The screens read the site's graph through the visitor's copy of it (`openYourCopy`), the one engine the page keeps
 * for the site: a second worker loading the same bundle would double the download and the load before the first screen
 * is ready. Each query asks for the copy again, so a copy whose worker has stopped is reopened.
 */
async function connectWorker(): Promise<Connection> {
  await afterFirstPaint();
  // The manifest first, so a page offline or a bundle missing fails with the screens' own words.
  await fetchManifest(new URL(`data/${SITE}/manifest.json`, document.baseURI).href);
  const { openYourCopy } = await import("@/data/commands");
  await openYourCopy(SITE);
  return {
    alive: true,
    run: async (id, params) => (await openYourCopy(SITE)).run(id as QueryId, params),
  };
}

async function fetchManifest(url: string): Promise<Manifest> {
  let response: Response;
  try {
    response = await fetch(url, { signal: AbortSignal.timeout(LOAD_TIMEOUT_MS) });
  } catch (cause) {
    if (!navigator.onLine) throw new DataError("offline", OFFLINE_TEXT, { cause });
    throw new DataError("unreachable", unreachableText(), { cause });
  }
  if (!response.ok) throw new DataError("unreachable", `Barid could not load the building graph (HTTP ${String(response.status)}).`);
  try {
    return (await response.json()) as Manifest;
  } catch (cause) {
    throw new DataError("invalid", "The building graph's manifest is not valid JSON.", { cause });
  }
}

const OFFLINE_TEXT = "You are offline, and Barid has no building data saved yet.";

/** An engine failure in the terms a screen acts on: offline, unreachable (try again), or invalid data. */
export function asDataError(error: unknown, online: () => boolean): DataError {
  if (error instanceof DataError) return error;
  const { name, message } = error instanceof Error ? error : new Error(String(error));
  if (name === "FetchError") {
    if (!online()) return new DataError("offline", OFFLINE_TEXT, { cause: error });
    return new DataError("unreachable", `Barid could not load the building graph. ${message}`, { cause: error });
  }
  if (name === "WorkerStopped") return new DataError("unreachable", message, { cause: error });
  return new DataError("invalid", `The building graph could not answer. ${message}`, { cause: error });
}

/** One engine per page, started on the first query. A failed start or a stopped engine is replaced on the next query. */
export class RelateSession {
  private readonly connect: () => Promise<Connection>;
  private readonly online: () => boolean;
  private connecting: Promise<Connection> | null = null;

  constructor(connect: () => Promise<Connection>, online: () => boolean = () => navigator.onLine) {
    this.connect = connect;
    this.online = online;
  }

  /** Run a catalogue query by id. Fails with a DataError. */
  async run(id: QueryId, params: Params): Promise<RunResult> {
    try {
      return await (await this.live()).run(id, params, QUERY_TIMEOUT_MS);
    } catch (error) {
      throw asDataError(error, this.online);
    }
  }

  private async live(): Promise<Connection> {
    const connecting = (this.connecting ??= this.connect());
    let connection: Connection;
    try {
      connection = await connecting;
    } catch (error) {
      if (this.connecting === connecting) this.connecting = null;
      throw error;
    }
    if (connection.alive) return connection;
    // The engine trapped, hung or crashed since the last query: start a new one.
    if (this.connecting === connecting) this.connecting = null;
    return (this.connecting ??= this.connect());
  }
}

const session = new RelateSession(connectWorker);

/** Run a catalogue query by id in the page's engine: rows by column name, their digest, and the engine's time in ms. */
export function runQuery<Id extends QueryId>(id: Id, params: QueryParams<Id>): Promise<RunResult> {
  return session.run(id, params);
}

export interface RelateOptions {
  session?: Pick<RelateSession, "run">;
  /** Reads the bundle file a field's query is joined with. */
  bundle?: (name: string) => Promise<unknown>;
  read?: FieldQueries;
  registry?: FieldRegistry;
}

/** Reads each field whose registry entry is a catalogue query, by running that query and shaping its rows. */
export function relateReader({ session: engine = session, bundle = bundleFile, read = READ, registry = FIELDS }: RelateOptions = {}): FieldReader {
  return async <K extends DatasetField>(field: K): Promise<Dataset[K]> => {
    const entry = registry[field];
    const spec = read[field];
    if (entry.origin !== "relate" || spec?.query !== entry.query) {
      throw new Error(`"${field}" has no catalogue reader for the query its registry entry names.`);
    }
    const [result, file] = await Promise.all([engine.run(spec.query, spec.params), spec.with ? bundle(spec.with) : undefined]);
    try {
      return spec.shape(result, file);
    } catch (cause) {
      throw new DataError("invalid", `The rows of ${spec.query} do not make ${entry.label}.`, { cause });
    }
  };
}
