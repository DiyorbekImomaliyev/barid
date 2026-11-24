import { beforeAll, describe, expect, it } from "vitest";

import { Engine, prepareStore } from "@/relate/engine";
import { newDb, sampleBundle } from "@/test/relate";

import { Q, type AppQuery } from "./queries";

let engine: Engine;

beforeAll(() => {
  const { manifest, graph } = sampleBundle();
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  engine = new Engine(db, "memory");
});

/** Parameters that point the sample-specific queries at real sample entities. */
const SAMPLE_PARAMS: Partial<Record<keyof typeof Q, Record<string, unknown>>> = {
  blastRadius: { fault: "SMP-F-001" },
  faultPath: { fault: "SMP-F-003" },
  node: { id: "SMP-B2-AHU-1" },
  nodePoints: { id: "SMP-B2-AHU-1" },
  nodeFaults: { id: "SMP-B2-AHU-1" },
  nodeContext: { id: "SMP-B1-Z2-R1" },
  similarDays: { day: "SMP-B2-EM-2026-08-20" },
};

function rows(name: keyof typeof Q) {
  const q: AppQuery = Q[name];
  return engine.query(q.statement, { ...q.defaults, ...SAMPLE_PARAMS[name] }).rows;
}

describe("explorer queries on the sample campus", () => {
  it.each(Object.keys(Q) as (keyof typeof Q)[])("%s runs in Relate WASM", (name) => {
    expect(() => rows(name)).not.toThrow();
  });

  it("declares every parameter its statement uses", () => {
    for (const q of Object.values(Q)) {
      const used = new Set([...q.statement.matchAll(/\$([A-Za-z_]\w*)/g)].map((m) => m[1]));
      expect([...used].sort(), q.id).toEqual(Object.keys(q.params).sort());
    }
  });

  it("counts the campus", () => {
    expect(rows("overview")[0]).toEqual({ buildings: 3, zones: 11, rooms: 22, equipment: 17, open_faults: 3 });
  });

  it("places buildings with open faults and metered energy", () => {
    const plan = rows("sitePlan");
    expect(plan.map((r) => r.id)).toEqual(["SMP-B1", "SMP-B2", "SMP-B3"]);
    const engineering = plan.find((r) => r.id === "SMP-B2");
    expect(engineering?.open_faults).toBe(1);
    expect(Number(engineering?.lon)).toBeCloseTo(51.44035, 4);
    expect(engineering?.energy_days).toBe(30);
    expect(rows("plants")[0]?.buildings).toEqual(expect.arrayContaining(["SMP-B1", "SMP-B2", "SMP-B3"]));
  });

  it("finds the blast radius of a fault downstream of its equipment", () => {
    const blast = rows("blastRadius")[0];
    expect(blast?.source).toBe("SMP-B2-AHU-1");
    expect(blast?.downstream).toEqual(expect.arrayContaining(["SMP-B2-AHU-1-VAV-1", "SMP-B2-Z1", "SMP-B2-Z1-R1"]));
    expect(blast?.symptoms).toEqual(expect.arrayContaining(["SMP-B2-Z1", "SMP-B2-Z2", "SMP-B2-Z3"]));
  });

  it("traces a fault back to the district cooling plant", () => {
    const path = rows("faultPath")[0]?.path as { id: string }[];
    expect(path.map((n) => n.id)).toEqual(["SMP-DCP", "SMP-B1-ETS", "SMP-B1-AHU-1", "SMP-B1-AHU-1-VAV-2"]);
  });

  it("lists open faults first, most severe first", () => {
    const faults = rows("faults");
    expect(faults.map((f) => f.id)).toEqual(["SMP-F-002", "SMP-F-003", "SMP-F-004", "SMP-F-001"]);
    expect(faults[3]?.judgments).toBe(1);
  });

  it("follows a judgment to its verified outcome", () => {
    const [judgment] = rows("judgments");
    expect(judgment?.evidence).toHaveLength(2);
    expect((judgment?.intervention as { status: string }).status).toBe("verified");
    expect((judgment?.outcome as { verdict: string; unit: string }).verdict).toBe("verified");
    expect((judgment?.outcome as { unit: string }).unit).toBe("kWh");
    expect(rows("outcomes")[0]?.applied_to).toEqual(["Engineering AHU-1"]);
  });

  it("explains an entity: points, faults and upstream chain", () => {
    expect(rows("nodePoints")).toHaveLength(4);
    expect(rows("nodeFaults")[0]?.id).toBe("SMP-F-001");
    const context = rows("nodeContext")[0];
    expect((context?.upstream as { id: string }[]).map((n) => n.id)).toEqual([
      "SMP-DCP",
      "SMP-B1-ETS",
      "SMP-B1-AHU-1",
      "SMP-B1-AHU-1-VAV-2",
      "SMP-B1-Z2",
      "SMP-B1-Z2-R1",
    ]);
  });

  it("searches load shapes by vector similarity and fault notes by text", () => {
    const similar = rows("similarDays");
    expect(similar.length).toBeGreaterThan(0);
    expect(similar.every((r) => typeof r.day === "string" && r.day.startsWith("SMP-B2-"))).toBe(true);
    expect(rows("faultSearch").map((r) => r.fault)).toContain("SMP-F-001");
  });
});
