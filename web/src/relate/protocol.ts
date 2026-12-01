/** Messages between the page and the Relate worker. Every request carries a reply id. */
import type { EngineInfo, LoadProgress, Manifest, Params, QueryResult, RunResult } from "./types";

export type WorkerRequest =
  | { kind: "open"; id: number; manifest: Manifest; base: string }
  /** A catalogue query by id: how every screen reads the graph. */
  | { kind: "run"; id: number; query: string; params: Params }
  /** A statement as text, for the query workbench only; it reaches the engine through the read-only guard. */
  | { kind: "query"; id: number; statement: string; params: Params };

export interface WorkerFailure {
  message: string;
  /** `FetchError` when a bundle file could not be fetched, `CatalogueError` for a refused run, else the engine's. */
  name: string;
  /** The WASM instance trapped and must be replaced. */
  trap: boolean;
  statement?: string;
}

export type WorkerResponse =
  | { kind: "progress"; id: number; progress: LoadProgress }
  | { kind: "opened"; id: number; info: EngineInfo }
  | { kind: "ran"; id: number; result: RunResult }
  | { kind: "result"; id: number; result: QueryResult }
  | { kind: "error"; id: number; error: WorkerFailure };
