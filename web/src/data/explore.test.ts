import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { activeZonesAt, coldWhileEmptyAt, faultZonesAt, findingOf, pickFinding, traceOf, wastingZonesAt, type ExploreFinding } from "@/data/explore";
import { itemsOf, needsYou } from "@/data/fields/today";
import { timeWindow, clampTime } from "@/data/time";
import type { Fault } from "@/data/types";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

const SITE = "qa-doh-campus";
const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../public/${path}`, import.meta.url)), "utf8"));
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z4:20251221T0700";

/** A fault with only what the helpers read. */
const fault = (rule: string, equipment: string, zones: string[], from: string, to: string | null): Fault =>
  ({ rule_id: rule, equipment, equipment_kind: "Zone", zones, first_seen: from, resolved_at: to }) as unknown as Fault;

describe("Explore's findings from the visitor's copy", () => {
  let catalogue: Catalogue;
  let all: ExploreFinding[];
  let needs: ExploreFinding[];

  beforeAll(async () => {
    const { manifest, graph } = bundle(SITE);
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
    const items = itemsOf(await catalogue.run("agent_inbox", { building: null, limit: 500 }), await catalogue.run("web_today_context", { limit: 500 }));
    all = items.map(findingOf);
    needs = all.filter((f) => needsYou(f.item.card));
  });

  it("places each card on its building, floors and room groups, by the card id Today uses", () => {
    const classrooms = all.find((f) => f.id === CLASSROOMS);
    expect(classrooms).toMatchObject({ building: "QA-DOH-LH", floors: ["LH-L1"], zones: ["LH-L1-Z4"], unit: null, status: "waste" });
    for (const f of all) expect(f.id).toBe(f.item.card.id);
  });

  it("selects the card a link names, an older judgment link's card, the first card, or none", () => {
    const state = { needs, all };
    expect(pickFinding(state, CLASSROOMS)?.id).toBe(CLASSROOMS);
    expect(pickFinding(state, null)?.id).toBe(needs[0]?.id);
    expect(pickFinding(state, "none")).toBeNull();
    expect(pickFinding(state, "C-nothing-like-it")).toBeNull();
    const judged = needs.find((f) => f.item.card.judgment);
    const judgment = judged?.item.card.judgment ?? "";
    expect(pickFinding(state, judgment)?.item.card.judgment).toBe(judgment);
    // A judgment that explains cards on several floors picks the one on the link's floor.
    const floor = judged?.floors[0] ?? null;
    expect(pickFinding(state, judgment, floor)?.floors).toContain(floor);
  });

  it("selects a decided card when the link names it, though only cards that need someone open by default", () => {
    const first = needs[0];
    if (!first) throw new Error("no card needs someone");
    const decided: ExploreFinding = { ...first, id: "C-decided", item: { ...first.item, card: { ...first.item.card, id: "C-decided", state: "approved" } } };
    const state = { needs, all: [...all, decided] };
    expect(pickFinding(state, "C-decided")?.id).toBe("C-decided");
    expect(pickFinding(state, null)?.id).not.toBe("C-decided");
  });

  it("reads a judgment's claim, question and checks from agent_judgment_trace", async () => {
    const judgment = all.find((f) => f.id === CLASSROOMS)?.item.card.judgment ?? null;
    expect(judgment).not.toBeNull();
    const trace = traceOf(await catalogue.run("agent_judgment_trace", { judgment: judgment ?? "" }));
    expect(trace?.id).toBe(judgment);
    expect(trace?.claim.length).toBeGreaterThan(20);
    expect(trace?.confidence).toBeGreaterThan(0);
    expect(trace?.runs.length).toBeGreaterThan(0);
    for (const run of trace?.runs ?? []) expect(typeof run.params).toBe("object");
    expect(traceOf({ rows: [] })).toBeNull();
    expect(() => traceOf({ rows: [{ judgment: null }] })).toThrow("no judgment");
  });
});

describe("what lights at the app time", () => {
  const t = new Date("2026-10-31T23:00:00+03:00").getTime();
  const faults = [
    fault("zone_overcooled_unscheduled", "LH-L1-Z4", ["LH-L1-Z4"], "2026-10-01T00:00:00+03:00", null),
    fault("zone_too_cold", "LH-L1-Z4", ["LH-L1-Z4"], "2026-10-31T20:00:00+03:00", null),
    fault("zone_too_cold", "LH-L1-Z1", ["LH-L1-Z1"], "2026-10-31T20:00:00+03:00", null),
    fault("zone_overcooled_unscheduled", "LH-L1-Z2", ["LH-L1-Z2"], "2026-09-01T00:00:00+03:00", "2026-09-30T00:00:00+03:00"),
  ];

  it("names the room groups a fault is open on, and only while it is open", () => {
    expect([...faultZonesAt(faults, t)].sort()).toEqual(["LH-L1-Z1", "LH-L1-Z4"]);
    expect([...wastingZonesAt(faults, t)]).toEqual(["LH-L1-Z4"]);
    expect([...wastingZonesAt(faults, new Date("2026-09-15T12:00:00+03:00").getTime())]).toEqual(["LH-L1-Z2"]);
  });

  it("calls a room group too cold while empty only when a waste rule holds there too", () => {
    expect([...coldWhileEmptyAt(faults, t)]).toEqual(["LH-L1-Z4"]);
  });

  it("lights a finding's room groups where its own rule is open, or all of them when the store has no such fault", () => {
    const finding = (rule: string, zones: string[]) => ({ zones, item: { card: { finding: { rule } } } }) as unknown as ExploreFinding;
    expect(activeZonesAt(faults, finding("zone_overcooled_unscheduled", ["LH-L1-Z4", "LH-L1-Z2"]), t)).toEqual(["LH-L1-Z4"]);
    expect(activeZonesAt(faults, finding("chiller_low_delta_t", ["LH-L1-Z4"]), t)).toBeNull();
    expect(activeZonesAt(faults, finding("zone_overcooled_unscheduled", []), t)).toBeNull();
  });
});

describe("the time window", () => {
  const clock = { meta: { as_of: "2026-10-31T23:00:00+03:00" } };

  it("is the 365 days that end at the store's last hour", () => {
    const { min, max } = timeWindow(clock);
    expect(new Date(max).toISOString()).toBe("2026-10-31T20:00:00.000Z");
    // The first hour that can be shown ends at 01:00 on 1 Nov 2025, local time.
    expect(new Date(min).toISOString()).toBe("2025-10-31T22:00:00.000Z");
    expect(Math.round((max - min) / 86_400_000)).toBe(365);
  });

  it("keeps the app time inside it", () => {
    const { min, max } = timeWindow(clock);
    expect(clampTime(clock, min - 1)).toBe(min);
    expect(clampTime(clock, max + 1)).toBe(max);
    expect(clampTime(clock, min + 3_600_000)).toBe(min + 3_600_000);
  });
});
