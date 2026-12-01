import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { QueryError, RelateClient, WorkerStopped } from "./client";
import type { WorkerRequest, WorkerResponse } from "./protocol";
import type { Manifest, RunResult } from "./types";

/** Stands in for the worker: records requests and replies when a test says so. */
class FakeWorker {
  static last: FakeWorker | null = null;
  onmessage: ((event: { data: WorkerResponse }) => void) | null = null;
  onerror: ((event: { message: string; preventDefault: () => void }) => void) | null = null;
  readonly sent: WorkerRequest[] = [];
  terminated = false;

  constructor() {
    FakeWorker.last = this;
  }

  postMessage(message: WorkerRequest) {
    this.sent.push(message);
  }

  terminate() {
    this.terminated = true;
  }

  reply(message: WorkerResponse) {
    this.onmessage?.({ data: message });
  }
}

function worker(): FakeWorker {
  if (!FakeWorker.last) throw new Error("no worker started");
  return FakeWorker.last;
}

const result: RunResult = { id: "agent_store_horizon", columns: ["first_day"], rows: [{ first_day: "2025-12-01" }], digest: "sha256:ab", ms: 1.5 };

describe("Relate client", () => {
  beforeEach(() => {
    vi.stubGlobal("Worker", FakeWorker);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("sends a catalogue run by id and resolves with its rows, digest and time", async () => {
    const client = new RelateClient();
    const ran = client.run("agent_store_horizon", {}, 5_000);
    const request = worker().sent[0];
    expect(request).toMatchObject({ kind: "run", query: "agent_store_horizon", params: {} });
    worker().reply({ kind: "ran", id: request?.id ?? 0, result });
    await expect(ran).resolves.toEqual(result);
  });

  it("passes load progress to the opener", async () => {
    const client = new RelateClient();
    const seen: string[] = [];
    const opened = client.open({} as Manifest, "https://example.test/data/x/", (p) => seen.push(p.phase));
    const id = worker().sent[0]?.id ?? 0;
    worker().reply({ kind: "progress", id, progress: { phase: "download", done: 1, total: 2 } });
    worker().reply({ kind: "error", id, error: { name: "FetchError", message: "Could not fetch nodes.jsonl.", trap: false } });
    await expect(opened).rejects.toMatchObject({ name: "FetchError" });
    expect(seen).toEqual(["download"]);
    expect(client.alive).toBe(true);
  });

  it("stops a worker that gives no answer in time, and fails every request after", async () => {
    vi.useFakeTimers();
    const client = new RelateClient();
    const ran = client.run("agent_store_horizon", {}, 5_000);
    vi.advanceTimersByTime(5_000);
    await expect(ran).rejects.toThrow(WorkerStopped);
    await expect(ran).rejects.toThrow(/no answer within 5 s/);
    expect(worker().terminated).toBe(true);
    expect(client.alive).toBe(false);
    await expect(client.run("agent_store_horizon", {})).rejects.toThrow(WorkerStopped);
  });

  it("stops after a trap, since the engine instance is dead", async () => {
    const client = new RelateClient();
    const ran = client.run("agent_store_horizon", {});
    worker().reply({ kind: "error", id: worker().sent[0]?.id ?? 0, error: { name: "RuntimeError", message: "unreachable", trap: true } });
    await expect(ran).rejects.toBeInstanceOf(QueryError);
    expect(client.alive).toBe(false);
  });

  it("fails pending requests when the worker cannot start, without a console error", async () => {
    const client = new RelateClient();
    const ran = client.run("agent_store_horizon", {});
    const preventDefault = vi.fn();
    worker().onerror?.({ message: "", preventDefault });
    await expect(ran).rejects.toThrow(/worker stopped/);
    expect(preventDefault).toHaveBeenCalled();
  });
});
