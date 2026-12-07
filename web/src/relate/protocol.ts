/** Messages between the page and the Relate worker. Every request carries a reply id. */
import type { ApplyResult } from "@/lib/commands";

import type { CopyStatus } from "./opfs";
import type { EngineInfo, LoadProgress, Manifest, Params, QueryResult, RunResult } from "./types";

export type WorkerRequest =
  | { kind: "open"; id: number; manifest: Manifest; base: string }
  /** A catalogue query by id: how every screen reads the graph. */
  | { kind: "run"; id: number; query: string; params: Params }
  /** A statement as text, for the query workbench only; it reaches the bundle's store through the read-only guard, never the copy. */
  | { kind: "query"; id: number; statement: string; params: Params }
  /** Open "your copy" of the bundle, or make it (`opfs.ts`). */
  | { kind: "copy-open"; id: number; manifest: Manifest; base: string }
  /** A catalogue query by id, on the copy; `profile` adds what PROFILE counts. */
  | { kind: "copy-run"; id: number; query: string; params: Params; profile?: boolean }
  /** A person's command, as data: the copy's only write, through the statement its kind names (`lib/commands.ts`). */
  | { kind: "copy-apply"; id: number; command: unknown }
  /** Delete the copy and make it again from the bundle. */
  | { kind: "copy-reset"; id: number }
  /** Load the copy's search entries, which it is made without; the reply comes once they are in. */
  | { kind: "copy-later"; id: number };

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
  | { kind: "copied"; id: number; status: CopyStatus }
  | { kind: "applied"; id: number; result: ApplyResult; status: CopyStatus }
  | { kind: "later"; id: number }
  | { kind: "error"; id: number; error: WorkerFailure };

/** Where "your copy" of a dataset lives in the origin-private file system: its Relate store and the record beside it. */
export function copyNames(dataset: string): { store: string; record: string } {
  // A Relate OPFS name is 1-64 characters from [A-Za-z0-9_-]; bundle stores start "barid-", so the two never meet.
  const id = dataset.replace(/[^A-Za-z0-9_-]/g, "-").slice(0, 48);
  return { store: `copy-${id}`, record: `copy-${id}.json` };
}
