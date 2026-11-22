/** Page-side handle on the Relate worker: promise-based requests with progress events. */
import type { WorkerFailure, WorkerRequest, WorkerResponse } from "./protocol";
import type { EngineInfo, LoadProgress, Manifest, Params, QueryResult } from "./types";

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

interface Pending {
  resolve: (value: never) => void;
  reject: (reason: Error) => void;
  onProgress?: (progress: LoadProgress) => void;
}

type Request = WorkerRequest extends infer R ? (R extends WorkerRequest ? Omit<R, "id"> : never) : never;

export class RelateClient {
  private readonly worker: Worker;
  private readonly pending = new Map<number, Pending>();
  private next = 1;

  constructor() {
    this.worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module", name: "relate" });
    this.worker.onmessage = ({ data }: MessageEvent<WorkerResponse>) => this.receive(data);
    this.worker.onerror = (event) => this.failAll(new Error(event.message || "The Relate worker stopped."));
  }

  open(manifest: Manifest, base: string, onProgress: (progress: LoadProgress) => void): Promise<EngineInfo> {
    return this.send({ kind: "open", manifest, base }, onProgress);
  }

  query(statement: string, params: Params = {}): Promise<QueryResult> {
    return this.send({ kind: "query", statement, params });
  }

  dispose() {
    this.worker.terminate();
    this.failAll(new Error("The Relate worker was replaced."));
  }

  private send<T>(request: Request, onProgress?: (progress: LoadProgress) => void): Promise<T> {
    const id = this.next++;
    return new Promise<T>((resolve, reject) => {
      this.pending.set(id, { resolve, reject, ...(onProgress ? { onProgress } : {}) });
      const message: WorkerRequest = { ...request, id };
      this.worker.postMessage(message);
    });
  }

  private receive(message: WorkerResponse) {
    const pending = this.pending.get(message.id);
    if (!pending) return;
    switch (message.kind) {
      case "progress":
        pending.onProgress?.(message.progress);
        return;
      case "opened":
        this.pending.delete(message.id);
        pending.resolve(message.info as never);
        return;
      case "result":
        this.pending.delete(message.id);
        pending.resolve(message.result as never);
        return;
      case "error":
        this.pending.delete(message.id);
        pending.reject(new QueryError(message.error));
    }
  }

  private failAll(error: Error) {
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
  }
}
