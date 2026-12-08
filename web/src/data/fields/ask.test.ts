import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { answerOf, answersOf, checksOf, compareRun, leadOf, modelName, ranInStore, storeName } from "./ask";

const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/data/${path}`, import.meta.url)), "utf8"));
const shipped = (site: string) => json(`${site}/sessions.json`) as { format: string; sessions: { judgments: string[]; record: Record<string, unknown> }[] };

const campus = answersOf(shipped("qa-doh-campus"));
const hotel = answersOf(shipped("qa-doh-hotel"));
/** The ids the bundle ships, in its order (newest recording first), read from the file itself. */
const ids = (site: string) => shipped(site).sessions.map((s) => String(s.record.id));
const flagship = campus.find((a) => a.id === "flagship");

describe("the recorded answers a bundle ships", () => {
  it("reads every campus answer, newest recording first, each with what it was recorded on", () => {
    expect(campus.map((a) => a.id)).toEqual(ids("qa-doh-campus"));
    // The flagship answer was recorded on the 2025 snapshot; the others on the store the site ships.
    expect(flagship?.store).toBe("stores/qa-doh-campus-2025.rl");
    expect(flagship?.asOf).toBe("2025-12-31");
    for (const a of campus) {
      expect(a.store).toMatch(/^stores\/qa-doh-campus(-2025)?\.rl$/);
      expect(a.asOf).toBe(a.store.endsWith("-2025.rl") ? "2025-12-31" : "2026-10-31");
      expect(modelName(a.model)).toMatch(/^Claude [A-Z][a-z]+ \d/);
      expect(a.question.length).toBeGreaterThan(20);
      expect(a.findings.length).toBeGreaterThan(0);
      expect(a.findings.every((f) => f.judgment?.startsWith("J-"))).toBe(true);
      expect(a.steps.map((s) => s.n)).toEqual(a.steps.map((_, i) => i + 1));
      expect(a.usage.durationMs).toBeGreaterThan(0);
    }
  });

  it("reads every hotel answer, recorded on the hotel's own store", () => {
    expect(hotel.length).toBeGreaterThan(0);
    expect(hotel.map((a) => a.id)).toEqual(ids("qa-doh-hotel"));
    for (const a of hotel) {
      expect(a.store).toBe("stores/qa-doh-hotel.rl");
      expect(a.question.length).toBeGreaterThan(20);
      expect(a.findings.every((f) => f.judgment?.startsWith("J-"))).toBe(true);
      expect(a.steps.map((s) => s.n)).toEqual(a.steps.map((_, i) => i + 1));
      expect(leadOf(a).split(/\s+/).length).toBeGreaterThan(3);
    }
  });

  it("opens on the answer's first sentence and names its checks once, in the order they ran", () => {
    if (!flagship) throw new Error("no flagship answer");
    // The opening line is the answer's own first sentence, whole.
    const lead = leadOf(flagship);
    expect(flagship.summary.startsWith(lead)).toBe(true);
    expect(lead).toMatch(/[.!?]$/);
    expect(lead.split(/\s+/).length).toBeGreaterThan(3);
    const checks = checksOf(flagship);
    expect(checks.length).toBeGreaterThan(3);
    expect(checks.every(ranInStore)).toBe(true);
    expect(checks.map((s) => s.n)).toEqual([...checks.map((s) => s.n)].sort((a, b) => a - b));
    // Every check is a catalogue query with its recorded rows and digest.
    for (const s of checks) {
      expect(s.query).toMatch(/^[a-z_]+$/);
      expect(s.digest).toMatch(/^sha256:[0-9a-f]{64}$/);
    }
    expect(flagship.steps[0]?.kind).toBe("listing");
    expect(storeName(flagship.store)).toBe("qa-doh-campus-2025.rl");
  });

  it("opens on a line that stands alone: a bare reply takes the sentence after it", () => {
    expect(leadOf({ summary: "Yes. The station returned water too little warmer than it was sent. More." })).toBe(
      "Yes. The station returned water too little warmer than it was sent.",
    );
    expect(leadOf({ summary: "Only partly. It kept to term hours. More." })).toBe("Only partly. It kept to term hours.");
    expect(leadOf({ summary: "Yes." })).toBe("Yes.");
    expect(leadOf({ summary: "The unit ran early on 15 days. It also ran late." })).toBe("The unit ran early on 15 days.");
    // Every shipped answer's opening line is a sentence of its own, never a bare yes or no.
    for (const a of campus) expect(leadOf(a).split(/\s+/).length).toBeGreaterThan(3);
  });

  it("finds the cards its judgments explain on the visitor's copy", async () => {
    const { manifest, graph } = bundle("qa-doh-campus");
    const queries = (json("qa-doh-campus/catalog.json") as { queries: CatalogQuery[] }).queries;
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    const { rows } = await new Catalogue(new Engine(db, "memory"), queries).run("agent_inbox", { building: null, limit: 500 });
    const explained = new Set(rows.map((r) => r.judgment).filter((j): j is string => typeof j === "string"));
    // An answer recorded on the store the site ships finds the cards its judgments explain on the copy.
    const current = campus.filter((a) => a.store === "stores/qa-doh-campus.rl");
    const withCards = current.filter((a) => a.findings.some((f) => f.judgment && explained.has(f.judgment)));
    expect(current.length).toBeGreaterThan(0);
    expect(withCards.length).toBeGreaterThanOrEqual(Math.ceil(current.length / 2));
  });
});

describe("one reader for both record formats", () => {
  const entry = shipped("qa-doh-campus").sessions[0];
  if (!entry) throw new Error("no shipped session");
  const calls = entry.record.tool_calls as Record<string, unknown>[];

  it("reads a format 2 record, and a call's own time and cost when it carries them", () => {
    // The recordings carry each call's time and cost; the first call here is read as one that does not.
    const bare = (c: Record<string, unknown>) => Object.fromEntries(Object.entries(c).filter(([k]) => k !== "ms" && k !== "cost_usd"));
    const timed = calls.map((c, i) => (i === 1 ? { ...c, ms: 12.5, cost_usd: 0.0021 } : i === 0 ? bare(c) : c));
    const two = answerOf({ ...entry, record: { ...entry.record, format: 2, tool_calls: timed } });
    expect(two.format).toBe(2);
    expect(two.steps[1]).toMatchObject({ ms: 12.5, costUsd: 0.0021 });
    expect(two.steps[0]).toMatchObject({ ms: null, costUsd: null });
    expect(two.steps.length).toBe(calls.length);
  });

  it("refuses a format it does not know and a file of another format", () => {
    expect(() => answerOf({ ...entry, record: { ...entry.record, format: 3 } })).toThrow(/format 3/);
    expect(() => answersOf({ format: "barid-sessions/9", sessions: [] })).toThrow(/barid-sessions\/9/);
    expect(() => answerOf({ ...entry, record: { ...entry.record, created_at: "yesterday" } })).toThrow(/recording time/);
  });

  it("reads a denied call as the guard wrote it", () => {
    const denied = calls.map((c, i) => (i === 1 ? { ...c, decision: "deny", reason: "not in the catalogue", row_count: null, digest: null } : c));
    const step = answerOf({ ...entry, record: { ...entry.record, tool_calls: denied } }).steps[1];
    expect(step).toMatchObject({ decision: "deny", reason: "not in the catalogue", rows: null });
    expect(step && ranInStore(step)).toBe(false);
  });
});

describe("a live run against its recording", () => {
  const recorded = { digest: "sha256:aa" };
  it("matches when the digests agree, says later data when the copy is newer, else differs", () => {
    expect(compareRun(recorded, { digest: "sha256:aa" }, "2025-12-31", "2026-10-31")).toBe("same");
    expect(compareRun(recorded, { digest: "sha256:bb" }, "2025-12-31", "2026-10-31")).toBe("later");
    expect(compareRun(recorded, { digest: "sha256:bb" }, "2025-12-31", "2025-12-31")).toBe("different");
    expect(compareRun({ digest: null }, { digest: "sha256:bb" }, null, "2026-10-31")).toBe("different");
  });

  it("names models as people say them", () => {
    expect(modelName("claude-opus-5-5")).toBe("Claude Opus 5.5");
    expect(modelName("claude-sonnet-4-5-20250929")).toBe("Claude Sonnet 4.5");
    expect(modelName("gpt-x")).toBe("gpt-x");
  });
});
