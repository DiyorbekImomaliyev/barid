import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { canonicalJson, eventHash } from "@/data/contract";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { ledgerFile, verdictText, verifyChain, type ChainEvent } from "./ledger-verify";

const SITE = "qa-doh-campus";
const REPO = fileURLToPath(new URL("../../../", import.meta.url));

let shipped: ChainEvent[];
let published: string | null;

beforeAll(async () => {
  const { manifest, graph } = bundle(SITE);
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  const catalog = JSON.parse(readFileSync(`${REPO}web/public/data/${SITE}/catalog.json`, "utf8")) as { queries: CatalogQuery[] };
  const { rows } = await new Catalogue(new Engine(db, "memory"), catalog.queries).run("web_audit_events", { limit: 5000 });
  shipped = rows
    .map((r) => ({
      id: r.id as string,
      seq: r.seq as number,
      kind: r.kind as ChainEvent["kind"],
      subject: r.subject as string,
      at: r.at as string,
      payload_json: r.payload as string,
      prev_hash: r.prev_hash as string,
      hash: r.hash as string,
    }))
    .reverse();
  published = (rows[0]?.published as string | null) ?? null;
}, 120_000);

/** An event that follows `prev`, written the way the writer writes it. */
async function next(prev: ChainEvent, payload: Record<string, unknown>, text = canonicalJson(payload)): Promise<ChainEvent> {
  const body = {
    id: `E-QA-DOH-${String(prev.seq + 1)}`,
    seq: prev.seq + 1,
    kind: "decided" as const,
    subject: "D-x",
    at: "2026-12-01T10:00:00Z",
    payload_json: text,
    prev_hash: prev.hash,
  };
  return { ...body, hash: await eventHash(body) };
}

describe("the shipped chain", () => {
  it("passes, and ends at the head the store was published with", async () => {
    const v = await verifyChain(shipped, published);
    expect(v).toMatchObject({ ok: true, events: shipped.length, firstBad: null, problem: null, builtThrough: shipped.length - 1, after: 0 });
    expect(v.head?.hash).toBe(published);
    expect(verdictText(v)).toContain(`${String(shipped.length)} events hold together`);
  });

  it("counts the events added after the published head, and still passes", async () => {
    const last = shipped.at(-1);
    if (!last) throw new Error("no events");
    const v = await verifyChain([...shipped, await next(last, { id: "a" })], published);
    expect(v).toMatchObject({ ok: true, after: 1, builtThrough: shipped.length - 1 });
    expect(verdictText(v)).toContain("1 event after the published head");
  });

  it("reports a changed payload at that event", async () => {
    const chain = shipped.map((e) => (e.seq === 20 ? { ...e, payload_json: e.payload_json.replace(/"[^"]+"/, '"changed"') } : e));
    const v = await verifyChain(chain, published);
    expect(v).toMatchObject({ ok: false, firstBad: "E-QA-DOH-20" });
    expect(v.problem).toContain("changed after it was written");
  });

  it("reports a removed event where the numbering skips", async () => {
    const v = await verifyChain(
      shipped.filter((e) => e.seq !== 12),
      published,
    );
    expect(v).toMatchObject({ ok: false, firstBad: "E-QA-DOH-13" });
    expect(v.problem).toContain("an event is missing or repeated");
  });

  it("reports two swapped events at the first of them", async () => {
    const chain = [...shipped];
    chain.splice(7, 2, ...chain.slice(7, 9).reverse());
    const v = await verifyChain(chain, published);
    expect(v).toMatchObject({ ok: false, firstBad: "E-QA-DOH-8" });
  });

  it("reports a head that no event has", async () => {
    const v = await verifyChain(shipped, "sha256:" + "1".repeat(64));
    expect(v.ok).toBe(false);
    expect(v.problem).toContain("no event has the published head");
  });

  it("reports a payload that is not canonical JSON", async () => {
    const last = shipped.at(-1);
    if (!last) throw new Error("no events");
    const event = await next(last, { b: 1 }, '{ "b": 1 }');
    const v = await verifyChain([...shipped, event], null);
    expect(v.problem).toBe("its payload is not canonical JSON");
    expect(v.firstBad).toBe(event.id);
  });
});

describe("the ledger as a file", () => {
  it("is one header line and one line per event, oldest first", async () => {
    const v = await verifyChain(shipped, published);
    const file = ledgerFile("QA-DOH", shipped, v, new Date("2026-12-01T10:00:00Z"));
    const lines = file.text.trimEnd().split("\n");
    expect(lines).toHaveLength(shipped.length + 1);
    expect(JSON.parse(lines[0] ?? "")).toMatchObject({ barid_ledger: 1, site: "QA-DOH", verification: { ok: true, events: shipped.length, head: published } });
    expect(lines.slice(1).map((l) => JSON.parse(l) as ChainEvent)).toEqual(shipped.map((e) => ({ ...e })));
    expect(file.name).toBe(`barid-ledger-QA-DOH-${String(shipped.length - 1)}.jsonl`);
  });

  it("holds the events the committed decisions clone holds", async () => {
    const clone = JSON.parse(readFileSync(`${REPO}stores/decisions/QA-DOH/graph.json`, "utf8")) as {
      nodes: { labels: string[]; properties: Record<string, unknown> }[];
    };
    const committed = clone.nodes
      .filter((n) => n.labels.includes("LedgerEvent"))
      .map((n) => {
        const { at, ...rest } = n.properties;
        delete rest.primary_label;
        // The clone's codec writes UTC as +00:00; the event's hashed text writes it as Z. Same instant.
        return { ...rest, at: (at as { value: string }).value.replace(/\+00:00$/, "Z") } as unknown as ChainEvent;
      })
      .sort((a, b) => a.seq - b.seq);
    const file = ledgerFile("QA-DOH", shipped, await verifyChain(shipped, published), new Date());
    const events = file.text.trimEnd().split("\n").slice(1).map((l) => JSON.parse(l) as ChainEvent);
    expect(events).toEqual(committed);
  });
});

describe("parity with barid audit verify", () => {
  const python = (() => {
    try {
      execFileSync("uv", ["--version"], { stdio: "pipe" });
      return true;
    } catch {
      return false;
    }
  })();
  const required = process.env.BARID_PARITY === "1";

  it.skipIf(!python && !required)("gives the verdict Python gives on the same store", async () => {
    const code = [
      "import json, relate",
      "from barid.agent.audit import verify",
      `db = relate.connect(${JSON.stringify(`${REPO}stores/${SITE}.rl`)}, read_only=True)`,
      "v = verify(db)",
      "print(json.dumps({'events': v.events, 'head': v.head.hash if v.head else None, 'first_bad': v.first_bad, 'problem': v.problem, 'published': v.published, 'ok': v.ok}))",
    ].join("\n");
    const out = execFileSync("uv", ["run", "--no-sync", "python", "-c", code], {
      cwd: REPO,
      encoding: "utf8",
      env: { ...process.env, DO_NOT_TRACK: "1", PYTHONPATH: `${REPO}src` },
    });
    const py = JSON.parse(out.trim().split("\n").at(-1) ?? "") as Record<string, unknown>;
    const v = await verifyChain(shipped, published);
    expect({ events: v.events, head: v.head?.hash ?? null, first_bad: v.firstBad, problem: v.problem, published: v.published, ok: v.ok }).toEqual(py);
  });
});
