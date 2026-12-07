/** Page-side handle on the Relate worker: promise-based requests with progress events. */
import type { ApplyResult } from "@/lib/commands";

import type { CopyStatus } from "./opfs";
import type { WorkerFailure, WorkerRequest, WorkerResponse } from "./protocol";
import type { EngineInfo, LoadProgress, Manifest, Params, QueryResult, RunResult } from "./types";

export class QueryError extends Error {
  readonly statement: string | undefined;
  readonly trap: boolean;

  constructor(failure: WorkerFailure) {
    super(failure.message);
    this.name = failure.name;
    this.statement = failure.statement;
    this.trap = failure.trap;
  }
}

/** The worker stopped, or gave no reply in time and was stopped; a new client is needed. */
export class WorkerStopped extends Error {
  constructor(message: string) {
    super(message);
    this.name = "WorkerStopped";
  }
}

interface Pending {
  resolve: (value: never) => void;
  reject: (reason: Error) => void;
  onProgress?: (progress: LoadProgress) => void;
  timer?: ReturnType<typeof setTimeout>;
}

type Request = WorkerRequest extends infer R ? (R extends WorkerRequest ? Omit<R, "id"> : never) : never;

export class RelateClient {
  private readonly worker: Worker;
  private readonly pending = new Map<number, Pending>();
  private next = 1;
  private stopped: WorkerStopped | null = null;

  constructor() {
    this.worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module", name: "relate" });
    this.worker.onmessage = ({ data }: MessageEvent<WorkerResponse>) => this.receive(data);
    this.worker.onerror = (event) => {
      event.preventDefault();
      this.stop(new WorkerStopped(event.message || "The Relate worker stopped."));
    };
  }

  /** False once the worker has stopped; every request then fails at once. */
  get alive(): boolean {
    return this.stopped === null;
  }

  open(manifest: Manifest, base: string, onProgress: (progress: LoadProgress) => void, timeoutMs?: number): Promise<EngineInfo> {
    return this.send({ kind: "open", manifest, base }, { onProgress, timeoutMs });
  }

  /** Run a catalogue query by id. A run with no reply within `timeoutMs` stops the worker, since a WASM call cannot be interrupted. */
  run(query: string, params: Params, timeoutMs?: number): Promise<RunResult> {
    return this.send({ kind: "run", query, params }, { timeoutMs });
  }

  /** Run a statement as text: the query workbench only. Screens use `run`. */
  query(statement: string, params: Params = {}): Promise<QueryResult> {
    return this.send({ kind: "query", statement, params }, {});
  }

  /** Open "your copy" of the bundle in this worker, or make it; progress reports the download and load when it is made. */
  openCopy(manifest: Manifest, base: string, onProgress: (progress: LoadProgress) => void, timeoutMs?: number): Promise<CopyStatus> {
    return this.send({ kind: "copy-open", manifest, base }, { onProgress, timeoutMs });
  }

  /** Run a catalogue query by id on the copy; `profile` adds what PROFILE counts. */
  runOnCopy(query: string, params: Params, timeoutMs?: number, profile = false): Promise<RunResult> {
    return this.send({ kind: "copy-run", query, params, profile }, { timeoutMs });
  }

  /** Apply a person's command to the copy: the one way to write to it. */
  applyToCopy(command: unknown, timeoutMs?: number): Promise<{ result: ApplyResult; status: CopyStatus }> {
    return this.send({ kind: "copy-apply", command }, { timeoutMs });
  }

  /**
   * Load the copy's search entries, which it is made without so the first screen is ready sooner; resolves once they
   * are in. No timeout: they load one statement at a time, and a hung statement stops the worker through the request
   * waiting behind it.
   */
  loadLaterOnCopy(): Promise<void> {
    return this.send({ kind: "copy-later" }, {});
  }

  /** Delete the copy and make it again from the bundle. */
  resetCopy(onProgress: (progress: LoadProgress) => void, timeoutMs?: number): Promise<CopyStatus> {
    return this.send({ kind: "copy-reset" }, { onProgress, timeoutMs });
  }

  dispose() {
    this.stop(new WorkerStopped("The Relate worker was replaced."));
  }

  private send<T>(request: Request, { onProgress, timeoutMs }: { onProgress?: (p: LoadProgress) => void; timeoutMs?: number | undefined }): Promise<T> {
    if (this.stopped) return Promise.reject(this.stopped);
    const id = this.next++;
    return new Promise<T>((resolve, reject) => {
      const pending: Pending = { resolve, reject, ...(onProgress ? { onProgress } : {}) };
      if (timeoutMs !== undefined) {
        const seconds = String(Math.round(timeoutMs / 1000));
        pending.timer = setTimeout(() => this.stop(new WorkerStopped(`The graph engine gave no answer within ${seconds} s.`)), timeoutMs);
      }
      this.pending.set(id, pending);
      const message: WorkerRequest = { ...request, id };
      this.worker.postMessage(message);
    });
  }

  private settle(id: number): Pending | undefined {
    const pending = this.pending.get(id);
    this.pending.delete(id);
    clearTimeout(pending?.timer);
    return pending;
  }

  private receive(message: WorkerResponse) {
    if (message.kind === "progress") {
      this.pending.get(message.id)?.onProgress?.(message.progress);
      return;
    }
    const pending = this.settle(message.id);
    if (!pending) return;
    switch (message.kind) {
      case "opened":
        pending.resolve(message.info as never);
        return;
      case "ran":
      case "result":
        pending.resolve(message.result as never);
        return;
      case "copied":
        pending.resolve(message.status as never);
        return;
      case "later":
        pending.resolve(undefined as never);
        return;
      case "applied":
        pending.resolve({ result: message.result, status: message.status } as never);
        return;
      case "error":
        pending.reject(new QueryError(message.error));
        if (message.error.trap) this.stop(new WorkerStopped(`The graph engine stopped: ${message.error.message}`));
    }
  }

  private stop(reason: WorkerStopped) {
    if (this.stopped) return;
    this.stopped = reason;
    this.worker.terminate();
    for (const id of [...this.pending.keys()]) this.settle(id)?.reject(reason);
  }
}
