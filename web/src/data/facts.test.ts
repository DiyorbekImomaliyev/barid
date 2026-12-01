import { beforeAll, describe, expect, it } from "vitest";

import { fixtureFetch } from "@/test/fixtures";
import { dollars } from "@/lib/format";

import { factsOf, type F } from "./facts";
import { PEG } from "./prefs";
import { sampleCampus, type CampusData } from "./source";
import { fixtureSource } from "./source-fixture";

let data: CampusData;
beforeAll(async () => {
  data = sampleCampus(await fixtureSource({ fetch: fixtureFetch().fetch, online: () => true }).load());
});

/** Every fact in the registry, wherever it sits in the result. */
function allFacts(value: unknown, out: F[] = [], seen = new Set<unknown>()): F[] {
  if (!value || typeof value !== "object" || seen.has(value)) return out;
  seen.add(value);
  if ("key" in value && "text" in value && "value" in value) {
    out.push(value as F);
    return out;
  }
  const children = value instanceof Map ? [...value.values()] : Object.values(value);
  for (const child of children) allFacts(child, out, seen);
  return out;
}

describe("facts registry", () => {
  it("gives each key one text, so a figure reads the same on every screen", () => {
    const facts = allFacts(factsOf(data));
    expect(facts.length).toBeGreaterThan(50);
    const byKey = new Map<string, string>();
    for (const f of facts) {
      expect(byKey.get(f.key) ?? f.text, f.key).toBe(f.text);
      byKey.set(f.key, f.text);
    }
  });

  it("computes the headline figures from the data, electricity first", () => {
    const facts = factsOf(data);
    // The classroom fix: 37,579 kWh of electricity saved, likely 33,472 to 41,685, measured.
    expect(facts.i1?.elec.value).toBe(37_579);
    expect(facts.i1?.elecLow.value).toBe(33_472);
    expect(facts.i1?.elecHigh.value).toBe(41_685);
    // The open break-day finding: 1,815 kWh a year (estimate), 372 kWh measured so far.
    expect(facts.lh.yearElec.value).toBe(1_815);
    expect(facts.lh.elec.value).toBe(372);
  });

  it("shows money once, in US dollars at the fixed peg, from the same figure", () => {
    const i1 = factsOf(data).i1;
    expect(PEG).toBe(3.64);
    expect(i1 && dollars(i1.qar.value)).toBe("1,342");
  });

  it("moves money, never kWh, when the person sets their own rate", () => {
    const stored = factsOf(data);
    const own = factsOf(data, stored.assumptions.tariff * 2);
    expect(own.i1?.elec.value).toBe(stored.i1?.elec.value);
    expect(own.lh.yearElec.value).toBe(stored.lh.yearElec.value);
    expect(own.i1?.qar.value).toBeCloseTo((stored.i1?.qar.value ?? 0) * 2, -1);
  });
});
