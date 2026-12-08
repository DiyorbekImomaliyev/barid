import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { episodesOf, isActive, splitAt, twinAtTime, type Episode } from "@/data/episodes";
import { findingOf, pickEpisode, type ExploreFinding } from "@/data/explore";
import { campusOf, faultsOf, rulesOf } from "@/data/fields/explore";
import { itemsOf } from "@/data/fields/today";
import { namesOf } from "@/data/names";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { bundle, newDb } from "@/test/relate";

const SITE = "qa-doh-campus";
const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../public/${path}`, import.meta.url)), "utf8"));
const at = (iso: string) => new Date(iso).getTime();
const LATEST = at("2026-10-31T23:00:00+03:00");
/** The Lecture Hall unit's card: its four first-floor room groups, the classrooms among them. */
const CLASSROOMS = "C-zone_overcooled_unscheduled:LH-L1-Z1:20251217T0600";

describe("findings in time, on the store", () => {
  let episodes: Episode[];
  let cards: ExploreFinding[];

  beforeAll(async () => {
    const { manifest, graph } = bundle(SITE);
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    const catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
    const campus = campusOf(await catalogue.run("web_explore_campus", {}));
    const faults = faultsOf(await catalogue.run("web_explore_faults", {}));
    const rules = rulesOf(await catalogue.run("web_explore_rules", {}));
    cards = itemsOf(await catalogue.run("agent_inbox", { building: null, limit: 500 }), await catalogue.run("web_today_context", { limit: 500 })).map(
      findingOf,
    );
    episodes = episodesOf({ campus, faults, rules }, namesOf({ campus }), cards);
  });

  it("makes one episode of each fault, matched to its card by the card's finding", () => {
    expect(episodes.length).toBeGreaterThan(cards.length);
    expect(episodes.filter((e) => e.card).length).toBe(cards.length);
    const classrooms = episodes.find((e) => e.id === CLASSROOMS);
    const card = cards.find((c) => c.id === CLASSROOMS)?.item.card;
    expect(card?.where.zones.length).toBeGreaterThan(1);
    expect(classrooms).toMatchObject({ title: card?.title, building: "QA-DOH-LH", zones: card?.where.zones });
  });

  it("names a finding without a card by its place and its rule's phrase, never an id", () => {
    const bare = episodes.filter((e) => !e.card);
    expect(bare.length).toBeGreaterThan(0);
    for (const e of bare) {
      expect(e.id).toBe(e.fault.id);
      expect(e.title).not.toMatch(/[A-Z]{2,}-[A-Z0-9]+-|undefined/);
    }
  });

  it("has an end for every finding the store resolved, and runs the ones it left open to the last hour", () => {
    const open = episodes.filter((e) => e.to === null);
    expect(open.length).toBeGreaterThan(0);
    expect(open.length).toBeLessThan(10);
    for (const e of episodes.filter((x) => x.to !== null)) expect(e.to).toBeGreaterThan(e.lastSeen);
  });

  it("marks, at the latest hour, only the places of the running findings that need someone", () => {
    const running = episodes.filter((e) => isActive(e, LATEST));
    expect(running.map((e) => e.to)).toEqual(running.map(() => null));
    const twin = twinAtTime(episodes, new Date(LATEST), LATEST);
    // A card a note keeps quiet is still running but is not drawn as an alarm (the store ships one such note).
    const quiet = running.filter((e) => e.card?.item.card.state === "suppressed");
    expect(quiet.length).toBeGreaterThan(0);
    const alarms = running.filter((e) => !e.card || e.card.item.card.state === "new");
    expect(new Set(twin.zoneStatus.keys())).toEqual(new Set(alarms.flatMap((e) => e.zones)));
    expect(new Set(twin.buildingStatus.keys())).toEqual(new Set(alarms.map((e) => e.building)));
    // The Lecture Hall's findings all ended: it reads calm now.
    expect(twin.buildingStatus.has("QA-DOH-LH")).toBe(false);
  });

  it("marks an ended finding while it was running, and not after", () => {
    const e = episodes.find((x) => x.id === CLASSROOMS);
    if (!e?.to) throw new Error("the classroom card's finding should have ended");
    const during = twinAtTime(episodes, new Date(e.from), e.from + 3_600_000);
    expect(during.zoneStatus.has("LH-L1-Z4")).toBe(true);
    expect(during.buildingStatus.has("QA-DOH-LH")).toBe(true);
    expect(twinAtTime(episodes, new Date(e.to), e.to).zoneStatus.has("LH-L1-Z4")).toBe(false);
  });

  it("splits a place's findings into running and earlier, earlier ones latest end first", () => {
    const here = episodes.filter((e) => e.zones.includes("ENG-L1-Z2"));
    const { running, earlier } = splitAt(here, LATEST);
    expect(running.length).toBeGreaterThan(0);
    expect(earlier.length).toBeGreaterThan(0);
    expect(running.every((e) => e.to === null)).toBe(true);
    expect(earlier.every((e) => e.to !== null && e.to <= LATEST)).toBe(true);
    for (let i = 1; i < earlier.length; i++) expect(earlier[i - 1]?.to ?? 0).toBeGreaterThanOrEqual(earlier[i]?.to ?? 0);
  });

  it("selects the finding a link names by card id or fault id, else the first running card", () => {
    const needs = cards;
    const state = { needs, all: cards, episodes };
    expect(pickEpisode(state, CLASSROOMS, null, LATEST)?.id).toBe(CLASSROOMS);
    const bare = episodes.find((e) => !e.card);
    expect(pickEpisode(state, bare?.id ?? "", null, LATEST)?.id).toBe(bare?.id);
    expect(pickEpisode(state, "none", null, LATEST)).toBeNull();
    expect(pickEpisode(state, "nothing-like-it", null, LATEST)).toBeNull();
    const first = pickEpisode(state, null, null, LATEST);
    expect(first && isActive(first, LATEST)).toBe(true);
  });
});
