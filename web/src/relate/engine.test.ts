import { describe, expect, it } from "vitest";

import { newDb, sampleBundle } from "@/test/relate";

import { Engine, prepareStore, ReadOnlyError } from "./engine";
import { checkReadOnly } from "./guard";

function memoryEngine() {
  const { manifest, graph } = sampleBundle();
  const db = newDb();
  prepareStore(db, manifest.schema, graph, manifest.types);
  return { engine: new Engine(db, "memory") };
}

describe("query runner", () => {
  it("runs parameterised reads and reports engine time", () => {
    const { engine } = memoryEngine();
    const result = engine.query("MATCH (z:Zone {id: $id}) RETURN z.name AS name", { id: "SMP-B1-Z1" });
    expect(result.columns).toEqual(["name"]);
    expect(result.rows).toEqual([{ name: "Reading hall" }]);
    expect(result.elapsedMs).toBeGreaterThanOrEqual(0);
  });

  it("refuses writes before they reach an in-memory store", () => {
    const { engine } = memoryEngine();
    expect(() => engine.query("MATCH (f:Fault) SET f.status = 'closed'")).toThrow(ReadOnlyError);
    expect(engine.query("MATCH (f:Fault {status: 'open'}) RETURN count(f) AS n").rows[0]?.n).toBe(3);
  });

  it("restores the store if a statement ever changes it", () => {
    // The word check runs first, so stand in an engine that reports a write for a read.
    const wrote = JSON.stringify({ columns: [], columnTypes: [], rows: [], elapsed_ms: 0, stats: { nodes_created: 1 }, error: null });
    let restores = 0;
    const engine = new Engine({ execute: () => wrote }, "memory", () => (restores += 1));
    expect(() => engine.query("RETURN 1")).toThrow(/reloaded/);
    expect(restores).toBe(1);
  });

  it("reads through an engine-enforced read-only store without the word check", () => {
    const db = newDb();
    const engine = new Engine(db, "opfs");
    expect(engine.query("RETURN 'CREATE' AS word").rows[0]?.word).toBe("CREATE");
  });
});

describe("read-only guard", () => {
  it.each([
    "MATCH (n) RETURN n LIMIT 5",
    "MATCH (n:Set {create: 1}) WHERE n.delete = $merge RETURN n.remove AS `SET` LIMIT 1",
    "MATCH (f:Fault) WHERE f.note CONTAINS 'CREATE a mess' RETURN f // DELETE everything",
    "CALL db.labels() YIELD label RETURN label",
    "MATCH (d:DayProfile) SEARCH d IN (VECTOR INDEX v FOR $q LIMIT 3) SCORE AS s RETURN d, s",
    "RETURN COUNT { MATCH (z:Zone) } AS zones",
    "MATCH path = (start:ModelVersion {id: $model})-[set:DERIVED_FROM*0..3]->(m) RETURN m.id LIMIT 1",
  ])("allows %s", (statement) => {
    expect(checkReadOnly(statement).ok).toBe(true);
  });

  it.each([
    ["CREATE (:X)", "CREATE"],
    ["MATCH (n) DETACH DELETE n", "DETACH"],
    ["MATCH (n) SET n.x = 1", "SET"],
    ["MERGE (n:X {id: 1})", "MERGE"],
    ["MATCH (n) CALL (n) { REMOVE n:Zone } RETURN n", "REMOVE"],
    ["FOREACH (x IN [1] | CREATE (:Y))", "FOREACH"],
    ["CREATE INDEX i FOR (n:A) ON (n.id)", "CREATE"],
    ["DROP INDEX i", "DROP"],
    ["ALTER CURRENT GRAPH TYPE SET { (a:A => {id :: STRING}) }", "ALTER"],
    ["UNWIND [1] AS i CALL (i) { RETURN i } IN TRANSACTIONS OF 1 ROWS RETURN i", "TRANSACTIONS"],
    ["CALL db.createLabel('X')", "db.createLabel"],
    ["call  db . createLabel('X')", "db.createLabel"],
  ])("refuses %s", (statement, word) => {
    const verdict = checkReadOnly(statement);
    expect(verdict.ok).toBe(false);
    expect(verdict.reason).toContain(word);
  });
});
