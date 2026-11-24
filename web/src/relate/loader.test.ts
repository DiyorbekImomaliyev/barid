import { describe, expect, it } from "vitest";

import { newDb, sampleBundle } from "@/test/relate";

import { countGraph, prepareStore } from "./engine";
import { CypherError, loadGraph, parseJsonl, run, typedKeys, typedSet } from "./loader";
import type { LoaderTypes } from "./types";

const NO_TYPES: LoaderTypes = {
  vectors: {},
  dates: [],
  datetimes: [],
  local_datetimes: [],
  times: [],
  local_times: [],
  durations: [],
  points: [],
  floats: [],
};

describe("loader", () => {
  it("loads the sample bundle with its schema and keeps counts and types", () => {
    const { manifest, graph } = sampleBundle();
    const db = newDb();
    const progress: number[] = [];
    const loaded = prepareStore(db, manifest.schema, graph, manifest.types, (done) => progress.push(done));

    expect(loaded.nodes).toBe(manifest.counts.nodes);
    expect(loaded.relationships).toBe(manifest.counts.relationships);
    expect(countGraph(db)).toEqual({ nodes: manifest.counts.nodes, relationships: manifest.counts.relationships });
    expect(progress.at(-1)).toBe(manifest.counts.nodes + manifest.counts.relationships);

    const kinds = run(
      db,
      `MATCH (d:DayProfile) WITH d LIMIT 1 MATCH (f:Fault {id: 'SMP-F-001'}) MATCH (b:Building {id: 'SMP-B1'})
       RETURN valueType(d.shape) AS shape, valueType(d.day) AS day, valueType(f.detected_at) AS at, valueType(b.loc) AS loc`,
    ).rows[0];
    const text = (value: unknown) => (typeof value === "string" ? value : "");
    expect(text(kinds?.shape)).toMatch(/^VECTOR/);
    expect(text(kinds?.day)).toMatch(/^DATE/);
    expect(text(kinds?.at)).toMatch(/^ZONED DATETIME/);
    expect(text(kinds?.loc)).toMatch(/^POINT/);
    const area = run(db, "MATCH (b:Building {id: 'SMP-B1'}) RETURN valueType(b.floor_area_m2) AS t").rows[0];
    expect(text(area?.t)).toMatch(/^FLOAT/);
    expect(run(db, "MATCH (n:_BaridLoad) RETURN count(n) AS n").rows[0]?.n).toBe(0);
  });

  it("enforces the Barid graph type in the browser engine", () => {
    const { manifest, graph } = sampleBundle();
    const db = newDb();
    prepareStore(db, manifest.schema, graph, manifest.types);
    expect(() => run(db, "CREATE (:Meter {id: 'M-X'})")).toThrow(CypherError);
  });

  it("builds typed SET clauses only for declared keys", () => {
    const types: LoaderTypes = { ...NO_TYPES, vectors: { shape: 24 }, dates: ["day"], points: ["loc"], floats: ["kwh"] };
    expect([...typedKeys(types)].sort()).toEqual(["day", "kwh", "loc", "shape"]);
    const clause = typedSet("x", types);
    expect(clause).toContain("vector(row.tp.`shape`.values, 24, FLOAT32)");
    expect(clause).toContain("x.`day` = date(row.tp.`day`)");
    expect(clause).toContain("point(row.tp.`loc`)");
    expect(clause).toContain("x.`kwh` = toFloat(row.tp.`kwh`)");
    expect(typedSet("x", NO_TYPES)).toBe("");
  });

  it("rebuilds a temporal key whose kind differs by entity, value by value", () => {
    const db = newDb();
    const types: LoaderTypes = { ...NO_TYPES, mixed_temporals: ["start"] };
    loadGraph(
      db,
      {
        nodes: [
          { id: "E1", labels: ["Event"], props: { id: "E1", start: { kind: "datetimes", text: "2026-03-01T18:00:00+03:00" } } },
          { id: "I1", labels: ["Intervention"], props: { id: "I1", start: { kind: "dates", text: "2026-03-02" } } },
          { id: "X1", labels: ["Event"], props: { id: "X1" } },
        ],
        rels: [],
      },
      types,
    );
    const rows = run(db, "MATCH (n) RETURN n.id AS id, valueType(n.start) AS t ORDER BY id").rows;
    expect(rows.map((r) => [r.id, r.t])).toEqual([
      ["E1", "ZONED DATETIME NOT NULL"],
      ["I1", "DATE NOT NULL"],
      ["X1", "NULL"],
    ]);
  });

  it("parses JSONL and skips blank lines", () => {
    expect(parseJsonl<{ a: number }>('{"a":1}\n\n{"a":2}\n')).toEqual([{ a: 1 }, { a: 2 }]);
  });

  it("raises engine errors from the envelope", () => {
    const db = newDb();
    expect(() => run(db, "RETURN 1 +")).toThrow(CypherError);
  });
});
