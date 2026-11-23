import { describe, expect, it } from "vitest";

import type { WireValue } from "@/relate/types";

import { entityIds, formatValue } from "./values";

describe("formatValue", () => {
  it("formats scalars, lists and maps", () => {
    expect(formatValue(null)).toBe("null");
    expect(formatValue(5200)).toBe("5,200");
    expect(formatValue(0.8234)).toBe("0.823");
    expect(formatValue(["a", 1])).toBe("[a, 1]");
    expect(formatValue({ a: 1 })).toBe("{a: 1}");
  });

  it("summarises long numeric lists and vectors", () => {
    expect(formatValue(Array.from({ length: 24 }, () => 0.5))).toBe("[24 numbers]");
    expect(formatValue({ values: [1, 2, 3] })).toBe("vector of 3");
  });

  it("shows points as coordinates and nodes by label and id", () => {
    expect(formatValue({ srid: 4326, x: 51.4391, y: -25.3164 })).toBe("25.3164° S, 51.4391° E");
    const node: WireValue = { kind: "node", id: 3, labels: ["Zone"], properties: { id: "Z-1" } };
    expect(formatValue(node)).toBe("(:Zone Z-1)");
  });
});

describe("entityIds", () => {
  it("finds known ids in nested values and nodes", () => {
    const known = new Set(["A", "B", "C"]);
    const value: WireValue = ["A", { x: "B", y: "nope" }, { kind: "node", id: 1, labels: [], properties: { id: "C" } }];
    expect([...entityIds(value, known)].sort()).toEqual(["A", "B", "C"]);
  });
});
