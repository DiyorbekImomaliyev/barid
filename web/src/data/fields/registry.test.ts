import { describe, expect, it } from "vitest";

import { EXPLORE_FIELDS } from "@/data/source";
import { READ } from "@/data/source-wasm";

import { DATASET_FIELDS, FIELDS } from "./registry";

describe("field registry", () => {
  it("names every Dataset field once, and Explore reads them all", () => {
    expect(new Set(DATASET_FIELDS).size).toBe(DATASET_FIELDS.length);
    expect([...EXPLORE_FIELDS].sort()).toEqual([...DATASET_FIELDS].sort());
  });

  it("serves the fields from the store and its bundle only", () => {
    expect(EXPLORE_FIELDS.map((f) => FIELDS[f].origin)).toEqual(["relate", "relate", "relate", "relate", "bundle", "bundle"]);
  });

  it("gives every field words for the message a failed read shows", () => {
    for (const field of DATASET_FIELDS) expect(FIELDS[field].label).not.toBe("");
  });

  it("names a catalogue query exactly for the fields the Relate source reads, and the same query", () => {
    for (const field of DATASET_FIELDS) {
      const entry = FIELDS[field];
      expect(entry.origin === "relate" ? entry.query : null).toBe(READ[field]?.query ?? null);
    }
  });
});
