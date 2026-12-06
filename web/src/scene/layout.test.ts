import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { beforeAll, describe, expect, it } from "vitest";

import { episodesOf, twinAtTime, type Episode } from "@/data/episodes";
import { findingOf } from "@/data/explore";
import { campusOf, faultsOf, rulesOf } from "@/data/fields/explore";
import { itemsOf } from "@/data/fields/today";
import type { Twin } from "@/data/model";
import { namesOf } from "@/data/names";
import type { Campus } from "@/data/types";
import { Catalogue } from "@/relate/catalogue";
import { Engine, prepareStore } from "@/relate/engine";
import type { CatalogQuery } from "@/relate/types";
import { buildSite, sameShape } from "@/scene/layout";
import { bundle, newDb } from "@/test/relate";

const SITE = "qa-doh-campus";
const json = (path: string): unknown => JSON.parse(readFileSync(fileURLToPath(new URL(`../../public/${path}`, import.meta.url)), "utf8"));
const LATEST = new Date("2026-10-31T23:00:00+03:00").getTime();

describe("the 3D site's shape, on the store", () => {
  let campus: Campus;
  let episodes: Episode[];

  beforeAll(async () => {
    const { manifest, graph } = bundle(SITE);
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    const catalogue = new Catalogue(new Engine(db, "memory"), (json(`data/${SITE}/catalog.json`) as { queries: CatalogQuery[] }).queries);
    campus = campusOf(await catalogue.run("web_explore_campus", {}));
    const faults = faultsOf(await catalogue.run("web_explore_faults", {}));
    const rules = rulesOf(await catalogue.run("web_explore_rules", {}));
    const cards = itemsOf(await catalogue.run("agent_inbox", { building: null, limit: 500 }), await catalogue.run("web_today_context", { limit: 500 })).map(
      findingOf,
    );
    episodes = episodesOf({ campus, faults, rules }, namesOf({ campus }), cards);
  });

  it("is the same at another hour: only the statuses differ, so the scene restyles instead of building anew", () => {
    const latest = buildSite(campus, twinAtTime(episodes, new Date(LATEST), LATEST));
    const earlier = episodes.find((e) => e.to !== null && e.to < LATEST);
    expect(earlier).toBeDefined();
    if (!earlier) return;
    const then = buildSite(campus, twinAtTime(episodes, new Date(LATEST), earlier.from + 3_600_000));
    const statuses = (s: typeof latest) => s.buildings.flatMap((b) => b.floors.flatMap((f) => f.tiles.map((t) => `${t.zone}=${t.status ?? ""}`)));
    expect(statuses(then)).not.toEqual(statuses(latest));
    expect(sameShape(latest, then)).toBe(true);
    const none: Twin = { asOf: new Date(LATEST), openFaults: [], zoneStatus: new Map(), floorStatus: new Map(), buildingStatus: new Map(), floorFaults: new Map() };
    expect(sameShape(latest, buildSite(campus, none))).toBe(true);
  });

  it("differs when a building, a floor or a room group differs", () => {
    const twin = twinAtTime(episodes, new Date(LATEST), LATEST);
    const site = buildSite(campus, twin);
    const fewer = buildSite({ ...campus, buildings: campus.buildings.slice(1) }, twin);
    expect(sameShape(site, fewer)).toBe(false);
    const zone = campus.zones[0];
    expect(zone).toBeDefined();
    if (!zone) return;
    const lessRooms = buildSite({ ...campus, rooms: campus.rooms.filter((r) => r.zone !== zone.id) }, twin);
    expect(sameShape(site, lessRooms)).toBe(false);
  });
});
