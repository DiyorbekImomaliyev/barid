import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { Catalogue, isQueryId } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

import { SCREEN_READS } from "./registry";
import {
  approvalChange,
  changeLines,
  effectLines,
  endedUndecided,
  expectFrom,
  isRunning,
  standingOf,
  figureOf,
  frameOf,
  itemsOf,
  measuredOf,
  runningNew,
  pathOf,
  placeParts,
  proofsOf,
  reasonWord,
  storeTime,
  twinOf,
  type TodayItem,
} from "./today";
import { hopsOf, stepFact } from "./today-path";

const SITE = "qa-doh-campus";
const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../../public/${path}`, import.meta.url)), "utf8"));

/** The Lecture Hall unit's card: four first-floor room groups cooled while empty and too cold, one cause. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

describe("what Today and Review read", () => {
  it("reads only the store and bundle files, never a fixture, by catalogue id", () => {
    for (const [read, entry] of Object.entries(SCREEN_READS)) {
      expect(entry.origin, read).not.toBe("fixture");
      if (entry.origin === "copy") expect(isQueryId(entry.query), entry.query).toBe(true);
      if (entry.origin === "bundle") expect((json(`data/${SITE}/manifest.json`) as { files: Record<string, string> }).files).toHaveProperty(read, entry.file);
    }
  });
});

describe("Today's and Review's fields from the campus bundle", () => {
  let catalogue: Catalogue;
  let items: TodayItem[];

  beforeAll(async () => {
    const { manifest, graph } = bundle(SITE);
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
    items = itemsOf(await catalogue.run("agent_inbox", { building: null, limit: 500 }), await catalogue.run("web_today_context", { limit: 500 }));
  });

  const item = (id: string) => {
    const found = items.find((i) => i.card.id === id);
    if (!found) throw new Error(`no card ${id}`);
    return found;
  };

  it("lists every card, each checked against the contract and joined to its place, in rank order", () => {
    expect(items.length).toBeGreaterThan(0);
    expect(items.map((i) => i.card.rank)).toEqual([...items.map((i) => i.card.rank)].sort((a, b) => a - b));
    for (const { card, place } of items) {
      expect(place, card.id).not.toBeNull();
      expect(place?.workOrder.id).toBe(card.work_order);
    }
  });

  it("says the place in the building's words, the ids kept for the tooltip", () => {
    const zones = item(CLASSROOMS).card.where.zones;
    expect(zones.length).toBeGreaterThan(1);
    expect(placeParts(item(CLASSROOMS))).toEqual([
      { label: "Lecture Hall", ids: "QA-DOH-LH" },
      { label: "level 1", ids: "LH-L1" },
      { label: `${String(zones.length)} room groups`, ids: zones.join(", ") },
    ]);
  });

  it("gives each card the store's one sentence on what approving does, and only that", () => {
    for (const { card } of items) {
      const lines = effectLines(card);
      expect(lines, card.id).toHaveLength(1);
      // A new work order opens, or the card joins one already open (a measured fix of the twin's).
      expect(lines[0]).toMatch(/^If you approve, (work order |this card joins open work order )/);
      expect(lines.join("\n")).toBe(card.effect_text.trim());
    }
  });

  it("leads with electricity in kWh, or says why there is no figure", () => {
    const figure = figureOf(item(CLASSROOMS).card.value);
    expect(figure).toMatchObject({ kind: "kwh", basis: "estimate", frame: "while it ran", simulated: true });
    const open = items.find((i) => i.card.finding.status === "open" && i.card.value.basis === "estimate");
    expect(open && figureOf(open.card.value)).toMatchObject({ kind: "kwh", frame: "a year" });
    const none = items.find((i) => i.card.value.basis === "none");
    expect(none && figureOf(none.card.value).kind).toBe("none");
    expect(frameOf("the fault window 2024-09-06 to 2024-11-30 (26 closed days)")).toBe("while it ran");
    expect(frameOf("the finding's 318 unscheduled hours, 21 Dec 2025 to 08 Feb 2026")).toBe("while it ran");
    expect(frameOf("per year if it continues, at its rate since 03 Oct 2026")).toBe("a year");
    expect(frameOf("measured from 2025-01-12 to 2025-12-31")).toBeNull();
  });

  it("needs you is what is running and undecided; ended faults wait under All, open ones first", () => {
    const running = items.filter((i) => i.card.finding.status === "open");
    expect(running.length).toBeGreaterThan(0);
    expect(items.filter((i) => runningNew(i.card)).map((i) => i.card.id)).toEqual(running.filter((i) => i.card.state === "new").map((i) => i.card.id));
    const ended = items.filter((i) => i.card.finding.status !== "open");
    expect(ended.length).toBeGreaterThan(0);
    for (const { card } of ended) {
      expect(runningNew(card), card.id).toBe(false);
      expect(endedUndecided(card), card.id).toBe(card.state === "new");
    }
    const firstEnded = items.findIndex((i) => i.card.finding.status !== "open");
    expect(items.slice(0, firstEnded).every((i) => i.card.finding.status === "open")).toBe(true);
  });

  it("says where a fault stands", () => {
    const run = items.find((i) => i.card.finding.status === "open" && i.card.finding.first_seen);
    expect(run && standingOf(run.card).running).toBe(true);
    expect(run && standingOf(run.card).text).toMatch(/^Running since \d{1,2} \w+ \d{4}$/);
    const end = items.find((i) => i.card.finding.status !== "open" && i.card.finding.last_seen);
    expect(end && standingOf(end.card).running).toBe(false);
    expect(end && standingOf(end.card).text).toMatch(/^Ended \d{1,2} \w+ \d{4}$/);
  });

  it("reads an ended fault's figure as what it cost while it ran, and never prints a zero estimate", () => {
    const e = items.find((i) => i.card.finding.status !== "open" && i.card.value.basis !== "none");
    expect(e && figureOf(e.card.value, false)).toMatchObject({ kind: "kwh", frame: "while it ran" });
    for (const { card } of items) {
      const f = figureOf(card.value, isRunning(card));
      if (f.kind === "kwh") expect(f.kwh, card.id).toBeGreaterThan(0);
      else expect(card.value.basis, card.id).toBe("none");
    }
  });

  it("previews an approval as the approve statement writes it", () => {
    const lines = approvalChange(item(CLASSROOMS), "facility manager").flatMap(changeLines);
    expect(lines).toContain("+ Decision D-<this approval>");
    expect(lines).toContain(`    -[:DECIDES]-> ${CLASSROOMS}`);
    expect(lines).toContain(`~ InboxItem ${CLASSROOMS}`);
    expect(lines).toContain("    state: new -> approved");
    // A work order the agent proposed moves from proposed to approved.
    const proposed = items.find((i) => i.place?.workOrder.status === "proposed" && i.card.state === "new");
    expect(proposed, "a card whose work order the agent proposed").toBeDefined();
    const change = proposed ? approvalChange(proposed, "x").flatMap(changeLines) : [];
    expect(change).toContain(`~ Intervention ${proposed?.card.work_order ?? ""}`);
    expect(change).toContain("    status: proposed -> approved");
    // A work order that does not exist yet is opened.
    const opened = items.find((i) => i.place?.workOrder.status === null);
    expect(opened && approvalChange(opened, "x").flatMap(changeLines)).toContain(`+ Intervention ${opened?.card.work_order ?? ""}`);
  });

  it("prefills the expected-use note as Python's expect_from does: narrowest scope, its rule, 30 days", () => {
    const { card } = item(CLASSROOMS);
    expect(expectFrom(card, { at: "2026-12-01T09:30:00Z" })).toEqual({
      reason: `Expected use: ${card.title}.`,
      scope: "unit",
      review_at: "2026-12-31",
      rule_ids: ["zone_overcooled_unscheduled"],
    });
    expect(expectFrom(card, { at: "2026-12-01T09:30:00Z", reason: "Exams" }).reason).toBe("Exams");
    expect(reasonWord("expected_use")).toBe("Expected use");
    expect(card.state).toBe("new");
  });

  it("draws the evidence path from the cooling plant to the rooms, then the rule and the finding", async () => {
    const path = pathOf(await catalogue.run("web_today_path", { card: CLASSROOMS }));
    expect(path.map((s) => s.kind)).toEqual(["CoolingPlant", "ETS", "AHU", "VAV", "Zone", "Rooms", "Rule", "Finding"]);
    expect(path.map((s) => s.step)).toEqual([1, 2, 3, 4, 5, 6, 7, 8]);
    expect(path[2]).toMatchObject({ ids: ["LH-AHU-2"], name: "First-floor classrooms" });
    // The card groups the findings of several room groups: the path walks from each, so each air box is drawn once.
    expect(path[4]?.ids).toEqual([...item(CLASSROOMS).card.where.zones].sort());
    expect(path[3]?.ids).toHaveLength(path[4]?.ids.length ?? 0);
    // Each step says one fact from the store, and points the model at its place.
    const facts = path.map(stepFact);
    expect(facts[0]).toBe("1,600\u00a0TR plant, supplies the site");
    expect(facts[4]).toBe("23.5\u00a0°C in use, 28\u00a0°C when empty");
    expect(facts[5]).toMatch(/^\d+ (classrooms|rooms: .+)$/);
    // The finding step covers every finding the card stands for, so its dates start when the card does.
    expect(facts[7]).toMatch(/^\d+ findings, \d[\d,]* episodes? over \d[\d,]* hours?, /);
    const hops = hopsOf(path, item(CLASSROOMS));
    expect(hops.map((h) => h.at.kind)).toEqual(["plant", "ets", "ahu", "zones", "zones", "zones", "building", "zones"]);
    expect(hops[1]).toMatchObject({ title: "Cooling station", ids: "ETS-LH" });
  });

  it("puts the card's own work order first, and reads each outcome's verdict as the store recorded it", async () => {
    // A card whose work order the graph holds reads it first; the classroom card's place has measured fixes beside it.
    const held = items.find((i) => i.place?.workOrder.status !== null && i.card.state === "new");
    expect(held, "a card whose work order the graph holds").toBeDefined();
    const own = measuredOf(await catalogue.run("web_today_outcome", { card: held?.card.id ?? "" }));
    expect(own[0]).toMatchObject({ own: true, workOrder: { id: held?.card.work_order } });
    const measured = measuredOf(await catalogue.run("web_today_outcome", { card: CLASSROOMS }));
    const outcomes = measured.flatMap((m) => (m.outcome ? [m.outcome] : []));
    expect(outcomes.length).toBeGreaterThan(0);
    for (const o of outcomes) {
      expect(o.verdict, o.id).toEqual(expect.any(String));
      expect(o.low ?? 0).toBeLessThanOrEqual(o.kwh);
      expect(o.high ?? 0).toBeGreaterThanOrEqual(o.kwh);
    }
  });

  it("colours the twin by the cards that need someone", () => {
    const twin = twinOf(items.filter((i) => runningNew(i.card)), new Date(0));
    const needing = items.filter((i) => runningNew(i.card));
    expect(needing.length).toBeGreaterThan(0);
    // The ended classroom card is not running, so the twin leaves its room group alone.
    expect(twin.zoneStatus.has("LH-L1-Z4")).toBe(false);
    for (const { card } of needing) for (const z of card.where.zones) expect(twin.zoneStatus.has(z), z).toBe(true);
  });
});

describe("proofs.json", () => {
  it("reads the pooled coverage on real meters exactly as the export wrote it", () => {
    const proofs = proofsOf(json(`data/${SITE}/proofs.json`));
    expect(proofs.simulated).toBe(false);
    expect(proofs.units).toBeGreaterThan(0);
    expect(proofs.covered).toBeLessThanOrEqual(proofs.units);
    expect(proofs.coveragePct).toBeCloseTo((100 * proofs.covered) / proofs.units, 1);
  });

  it("refuses a file in another format", () => {
    expect(() => proofsOf({ format: "barid-proofs/0" })).toThrow(/not barid-proofs\/1/);
  });
});

describe("store times", () => {
  it("reads the store's zoned date-times", () => {
    expect(storeTime("2025-12-21T07:00:00+03:00[Asia/Qatar]")?.toISOString()).toBe("2025-12-21T04:00:00.000Z");
    expect(storeTime(null)).toBeNull();
  });
});
