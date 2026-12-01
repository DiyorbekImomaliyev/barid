import { describe, expect, it } from "vitest";

import { CAMPUS_FIELDS, EXPLORE_FIELDS, HOTEL_FIELDS } from "@/data/source";
import { READ } from "@/data/source-wasm";

import { FieldsInUse } from "./in-use";
import { DATASET_FIELDS, FIELDS, fixtureFields, type FieldRegistry } from "./registry";

describe("field registry", () => {
  it("names every Dataset field once, and Explore, the sample campus and the hotel cover them all", () => {
    expect(new Set(DATASET_FIELDS).size).toBe(DATASET_FIELDS.length);
    expect([...new Set([...EXPLORE_FIELDS, ...CAMPUS_FIELDS, ...HOTEL_FIELDS])].sort()).toEqual([...DATASET_FIELDS].sort());
  });

  it("serves Explore from the store and its bundle only, never a fixture", () => {
    expect(fixtureFields(EXPLORE_FIELDS)).toEqual([]);
    expect(EXPLORE_FIELDS.map((f) => FIELDS[f].origin)).toEqual(["relate", "relate", "relate", "relate", "bundle", "bundle"]);
  });

  it("gives every field words for the Sample pill", () => {
    for (const field of DATASET_FIELDS) expect(FIELDS[field].label).not.toBe("");
  });

  it("names a catalogue query exactly for the fields the Relate source reads, and the same query", () => {
    for (const field of DATASET_FIELDS) {
      const entry = FIELDS[field];
      expect(entry.origin === "relate" ? entry.query : null).toBe(READ[field]?.query ?? null);
    }
  });

  it("keeps only the fixture fields among those read, in registry order", () => {
    expect(fixtureFields(["sampleSeries", "meta", "judgments", "sampleSeries"])).toEqual(["judgments", "sampleSeries"]);
    expect(fixtureFields([])).toEqual([]);
  });

  it("drops a field from the pill once it comes from a catalogue query", () => {
    const swapped: FieldRegistry = { ...FIELDS, mv: { origin: "bundle", file: "series.json", label: "measured savings" } };
    expect(fixtureFields(["mv", "judgments"], swapped)).toEqual(["judgments"]);
    expect(fixtureFields(["mv"], swapped)).toEqual([]);
  });
});

describe("fields in use", () => {
  it("holds a field while any reader of it is mounted", () => {
    const inUse = new FieldsInUse();
    const releaseA = inUse.hold(["meta", "faults"]);
    const releaseB = inUse.hold(["meta"]);
    expect(inUse.snapshot()).toEqual(["faults", "meta"]);
    releaseA();
    expect(inUse.snapshot()).toEqual(["meta"]);
    releaseA();
    expect(inUse.snapshot()).toEqual(["meta"]);
    releaseB();
    expect(inUse.snapshot()).toEqual([]);
  });

  it("keeps one snapshot until the set changes, and notifies only on change", () => {
    const inUse = new FieldsInUse();
    let calls = 0;
    const stop = inUse.subscribe(() => {
      calls += 1;
    });
    const release = inUse.hold(["hotel"]);
    const first = inUse.snapshot();
    inUse.hold(["hotel"]);
    expect(inUse.snapshot()).toBe(first);
    expect(calls).toBe(1);
    release();
    expect(calls).toBe(1);
    stop();
  });

  it("drives the pill: a screen shows Sample while it reads any fixture field", () => {
    const inUse = new FieldsInUse();
    const swapped: FieldRegistry = Object.fromEntries(
      DATASET_FIELDS.map((f) => [f, f === "hotel" ? FIELDS[f] : { origin: "relate", query: `web_${f}`, label: FIELDS[f].label }]),
    ) as FieldRegistry;
    const release = inUse.hold(CAMPUS_FIELDS);
    expect(fixtureFields(inUse.snapshot(), swapped)).toEqual([]);
    inUse.hold(HOTEL_FIELDS);
    expect(fixtureFields(inUse.snapshot(), swapped)).toEqual(["hotel"]);
    release();
  });
});
