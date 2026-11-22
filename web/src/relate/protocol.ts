/** Messages between the page and the Relate worker. Every request carries a reply id. */
import type { EngineInfo, LoadProgress, Manifest, Params, QueryResult } from "./types";

export type WorkerRequest =
  | { kind: "open"; id: number; manifest: Manifest; base: string }
  | { kind: "query"; id: number; statement: string; params: Params };

export interface WorkerFailure {
  message: string;
  name: string;
  /** The WASM instance trapped and must be replaced. */
  trap: boolean;
  statement?: string;
}

export type WorkerResponse =
  | { kind: "progress"; id: number; progress: LoadProgress }
  | { kind: "opened"; id: number; info: EngineInfo }
  | { kind: "result"; id: number; result: QueryResult }
  | { kind: "error"; id: number; error: WorkerFailure };
