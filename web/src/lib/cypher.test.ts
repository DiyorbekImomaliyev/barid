import { describe, expect, it } from "vitest";

import { EXPLORER_QUERIES, Q } from "@/data/queries";

import { findParams, formatParamValue, parseParamValue, tokenize } from "./cypher";

const kinds = (statement: string) =>
  tokenize(statement)
    .filter((t) => t.kind !== "text")
    .map((t) => `${t.kind}:${t.text}`);

describe("tokenize", () => {
  it("round-trips every explorer statement", () => {
    for (const query of [...EXPLORER_QUERIES, ...Object.values(Q)]) {
      expect(
        tokenize(query.statement)
          .map((t) => t.text)
          .join(""),
      ).toBe(query.statement);
    }
  });

  it("colours keywords, labels, params, strings, numbers and comments", () => {
    expect(kinds("MATCH (z:Zone {id: $id})-[:FEEDS|SERVES]->(r) // tail\nRETURN 'x', 42")).toEqual([
      "keyword:MATCH",
      "label::Zone",
      "param:$id",
      "label::FEEDS|SERVES",
      "comment:// tail",
      "keyword:RETURN",
      "string:'x'",
      "number:42",
    ]);
  });

  it("does not take map values for labels", () => {
    expect(kinds("RETURN {name: n.name}")).toEqual(["keyword:RETURN"]);
  });

  it("tells functions from keywords", () => {
    expect(kinds("RETURN count(n), COUNT { MATCH (n) }")).toEqual([
      "keyword:RETURN",
      "function:count",
      "keyword:COUNT",
      "keyword:MATCH",
    ]);
  });

  it("survives unterminated strings and comments", () => {
    expect(tokenize("RETURN 'open").at(-1)).toEqual({ kind: "string", text: "'open" });
    expect(tokenize("RETURN 1 /* open").at(-1)).toEqual({ kind: "comment", text: "/* open" });
  });
});

describe("findParams", () => {
  it("lists params once, in order, outside strings and comments", () => {
    expect(findParams("MATCH (n {id: $id}) WHERE n.x = '$no' // $nope\nRETURN $limit, $id")).toEqual(["id", "limit"]);
  });

  it("matches every explorer query's declared params", () => {
    for (const query of EXPLORER_QUERIES) {
      expect(findParams(query.statement).sort()).toEqual(Object.keys(query.params).sort());
    }
  });
});

describe("param values", () => {
  it("parses JSON when it can and keeps text otherwise", () => {
    expect(parseParamValue("25")).toBe(25);
    expect(parseParamValue("true")).toBe(true);
    expect(parseParamValue('["a", 1]')).toEqual(["a", 1]);
    expect(parseParamValue("SMP-F-002")).toBe("SMP-F-002");
    expect(parseParamValue("  ")).toBe("");
  });

  it("formats values so they parse back to themselves", () => {
    for (const value of ["SMP-F-002", "25", 25, true, ["a"], { k: 1 }, ""]) {
      expect(parseParamValue(formatParamValue(value))).toEqual(value);
    }
  });
});
