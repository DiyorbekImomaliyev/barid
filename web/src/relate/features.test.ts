import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { isQueryId } from "@/relate/catalogue";

import { featuresOf, QUERY_FEATURES, RELATE_FEATURES, type RelateFeature } from "./features";

const CATALOG = fileURLToPath(new URL("../../../queries/catalog/", import.meta.url));

/** How each feature shows in a query's text, once its header comments are left out. */
const IN_TEXT: Readonly<Record<RelateFeature, RegExp>> = {
  allShortest: /\bALL\s+SHORTEST\b/,
  shortestGroups: /\bSHORTEST\s+\d+\s+GROUPS\b/,
  // A parenthesised path pattern followed by its quantifier: {m,n}, {n}, or + / * before the next node.
  qpp: /\)\s*(\{\d*\s*,\s*\d*\}|\{\d+\}|[+*](?=\s*\())/,
  vector: /\bVECTOR\s+INDEX\b/,
  fulltext: /\bFULLTEXT\s+INDEX\b/,
};

/** Every catalogue query's statement, its `//` header left out. */
const statements = readdirSync(CATALOG)
  .filter((f) => f.endsWith(".cypher"))
  .map((f) => ({
    id: f.replace(/\.cypher$/, ""),
    text: readFileSync(`${CATALOG}${f}`, "utf8")
      .split("\n")
      .filter((line) => !line.trimStart().startsWith("//"))
      .join("\n"),
  }));

describe("the Relate features each catalogue query uses", () => {
  it("are exactly what its text uses, for every query in queries/catalog", () => {
    expect(statements.length).toBeGreaterThan(40);
    const read = Object.fromEntries(
      statements.flatMap(({ id, text }) => {
        const used = (Object.keys(IN_TEXT) as RelateFeature[]).filter((f) => IN_TEXT[f].test(text));
        return used.length ? [[id, used.sort()]] : [];
      }),
    );
    const mapped = Object.fromEntries(Object.entries(QUERY_FEATURES).map(([id, f]) => [id, [...f].sort()]));
    expect(mapped).toEqual(read);
  });

  it("name only catalogue queries, each feature once", () => {
    for (const [id, features] of Object.entries(QUERY_FEATURES)) {
      expect(isQueryId(id), id).toBe(true);
      expect(new Set(features).size, id).toBe(features.length);
    }
  });

  it("are said once each, in a fixed order, for the queries behind a card", () => {
    expect(featuresOf(["web_today_path", "web_today_outcome", "agent_affected", "agent_similar_days"]).map((f) => RELATE_FEATURES[f])).toEqual([
      "all shortest paths",
      "quantified path",
      "vector search",
    ]);
    expect(featuresOf(["web_today_outcome"])).toEqual([]);
  });
});
